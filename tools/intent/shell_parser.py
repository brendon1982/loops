"""Tree-sitter shell command parsing for intent signatures.

Parses shell commands with the ``tree_sitter_bash`` / ``tree_sitter_powershell``
grammars (via the shared ``tools.code.ts_adapter`` parsing foundation) and
walks the resulting CST to extract the semantic segments that
``tools.intent.shell.shell_intent`` keys on.

Design (goal 73):

* ``shell_kind == "posix"`` -> bash grammar.
* ``shell_kind == "powershell"`` -> PowerShell grammar.
* ``shell_kind == "cmd"`` -> ``parse_shell_command`` returns ``None``;
  the caller falls back to the text-based parser in ``shell.py``.

The CST walk yields one entry per top-level command segment:

``(tokens, redirect_target)``

where ``tokens`` is the command's words (program + arguments, quotes
stripped) — directly consumable by ``shell._classify_shell`` — and
``redirect_target`` is the output redirection target (``""`` when the
command has none). Pipelines and ``&&``/``||``/``;`` chains are split
into their segments so every segment is keyed, not just the first.

If the parse produces ERROR/MISSING nodes, ``segments_from_tree``
returns ``None`` and the caller falls back to a prefix-based key.
"""

from __future__ import annotations

import importlib
import re

from tools.code.ts_adapter import parse_source

#: ``shell_kind`` -> tree-sitter language package name.
_SHELL_PACKAGES = {
    "posix": "tree_sitter_bash",
    "powershell": "tree_sitter_powershell",
}

#: Cache of ``tree_sitter.Language`` objects keyed by package name.
_LANGUAGES: dict[str, object] = {}

# Node types that group commands but are NOT walked into for intent
# extraction: subshells, compound statements, and command substitutions
# contain nested commands that are not top-level operations.
_OPAQUE_TYPES = frozenset({
    # bash
    "subshell",
    "compound_statement",
    "command_substitution",
    "if_statement",
    "for_statement",
    "while_statement",
    "until_statement",
    "case_statement",
    "function_definition",
    "test_command",
    # powershell
    "if_statement",
    "foreach_statement",
    "while_statement",
    "do_statement",
    "switch_statement",
    "try_statement",
    "function_statement",
    "statement_block",
    "sub_expression",
})

# PowerShell cmdlets whose primary target is the repository, not a file.
_PS_REPO_CMLETS = {
    "git",
    "invoke-gitcommand",
}


def _language(package: str):
    """Return (and memoize) the ``tree_sitter.Language`` for a package."""
    lang = _LANGUAGES.get(package)
    if lang is None:
        module = importlib.import_module(package)
        from tree_sitter import Language
        lang = Language(module.language())
        _LANGUAGES[package] = lang
    return lang


def parse_shell_command(command: str, shell_kind: str):
    """Parse a shell command into a CST.

    Returns ``(tree, root_node)`` for ``posix``/``powershell``, or
    ``None`` for ``cmd`` (the caller falls back to the text parser).
    Raises ``ImportError`` when the grammar package is not installed.
    """
    package = _SHELL_PACKAGES.get(shell_kind)
    if package is None:
        return None
    tree = parse_source(command, _language(package))
    return tree, tree.root_node


def has_parse_errors(root_node) -> bool:
    """True when the CST contains ERROR or MISSING nodes."""
    stack = [root_node]
    while stack:
        node = stack.pop()
        if node.is_error or node.is_missing:
            return True
        stack.extend(node.children)
    return False


def _unquote(text: str) -> str:
    """Strip one layer of matching quotes from a word's text."""
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        return text[1:-1]
    return text


def _word_text(node) -> str:
    """Decoded, unquoted text of a bash ``word`` node."""
    return _unquote(node.text.decode("utf-8", errors="replace"))


def _bash_command_tokens(node) -> list[str]:
    """Tokens of a bash ``command`` node: program + argument words.

    Variable assignments (``FOO=bar``) are kept as tokens — the
    classifier strips them. ``string`` nodes (double-quoted text, e.g.
    the argument of ``python -c``) are unquoted and kept so the
    classifier can find file paths inside inline scripts. Redirections
    are not part of the command node; the caller extracts them
    separately.
    """
    tokens: list[str] = []
    for child in node.children:
        if child.type in {"command_name", "word"}:
            tokens.append(_word_text(child))
        elif child.type == "string":
            tokens.append(_unquote(child.text.decode("utf-8", errors="replace")))
    return tokens


def _bash_redirect_target(node) -> str:
    """Output redirection target of a bash ``redirected_statement``.

    Handles ``file_redirect`` (``> file``, ``>> file``) and
    ``heredoc_redirect`` (the heredoc body is not a file target, so
    heredocs yield ``""``).
    """
    for child in node.children:
        if child.type == "file_redirect":
            parts = [c for c in child.children if c.type == "word"]
            if parts:
                return _word_text(parts[-1]).replace("\\", "/")
    return ""


def _bash_segments(root_node) -> list[tuple[list[str], str]] | None:
    """Walk a bash CST into ``(tokens, redirect_target)`` segments.

    Returns ``None`` when the tree contains ERROR/MISSING nodes.
    """
    if has_parse_errors(root_node):
        return None
    segments: list[tuple[list[str], str]] = []
    _bash_walk(root_node, segments)
    return segments


def _bash_walk(node, segments: list[tuple[list[str], str]]) -> None:
    """Recursively collect command segments from a bash node.

    ``list`` nodes (``&&``/``||`` chains) and ``pipeline`` nodes are
    split into their command children; ``redirected_statement``
    unwraps to its inner command plus the redirect target; opaque
    nodes (subshells, compound statements, command substitutions) are
    not walked into.
    """
    kind = node.type
    if kind in _OPAQUE_TYPES:
        return
    if kind == "program":
        for child in node.children:
            _bash_walk(child, segments)
        return
    if kind == "list":
        for child in node.children:
            _bash_walk(child, segments)
        return
    if kind == "pipeline":
        for child in node.children:
            _bash_walk(child, segments)
        return
    if kind == "redirected_statement":
        redirect = _bash_redirect_target(node)
        for child in node.children:
            if child.type == "command":
                segments.append((_bash_command_tokens(child), redirect))
                return
        return
    if kind == "command":
        segments.append((_bash_command_tokens(node), ""))
        return
    if kind == "declaration_command":
        # Pure variable assignment: no command to classify.
        return
    if kind == "variable_assignment":
        return
    # Anything else (program, comment, ...) contributes nothing.


def _ps_command_tokens(node) -> list[str]:
    """Tokens of a PowerShell ``command`` node: cmdlet + arguments.

    Only ``generic_token`` leaves are taken as argument words;
    structured expressions (strings, variables, arrays) are skipped —
    they rarely carry the primary file target and their text is noisy.
    Redirections are excluded (the caller extracts them separately).
    """
    tokens: list[str] = []
    for child in node.children:
        if child.type == "command_name":
            tokens.append(child.text.decode("utf-8", errors="replace"))
        elif child.type == "command_elements":
            for element in child.children:
                if element.type == "generic_token":
                    tokens.append(
                        element.text.decode("utf-8", errors="replace"))
                elif element.type == "redirection":
                    # Skip the whole redirection subtree: its target
                    # tokens are not command arguments.
                    continue
    return tokens


def _ps_redirect_target(node) -> str:
    """Output redirection target of a PowerShell ``command`` node."""
    for child in node.children:
        if child.type != "command_elements":
            continue
        for element in child.children:
            if element.type != "redirection":
                continue
            for part in element.children:
                if part.type == "redirected_file_name":
                    words = [w for w in part.children
                             if w.type == "generic_token"]
                    if words:
                        return words[-1].text.decode(
                            "utf-8", errors="replace").replace("\\", "/")
    return ""


def _ps_segments(root_node) -> list[tuple[list[str], str]] | None:
    """Walk a PowerShell CST into ``(tokens, redirect_target)`` segments.

    Returns ``None`` when the tree contains ERROR/MISSING nodes.
    """
    if has_parse_errors(root_node):
        return None
    segments: list[tuple[list[str], str]] = []
    _ps_walk(root_node, segments)
    return segments


def _ps_walk(node, segments: list[tuple[list[str], str]]) -> None:
    """Recursively collect command segments from a PowerShell node.

    ``pipeline`` nodes are split on ``|`` and on ``pipeline_chain_tail``
    (``&&``/``||``); ``;``-separated statements are separate
    ``pipeline`` children of the ``statement_list``. Opaque nodes
    (``if_statement``, ``statement_block``, ...) are not walked into.
    """
    kind = node.type
    if kind in _OPAQUE_TYPES:
        return
    if kind == "program":
        for child in node.children:
            _ps_walk(child, segments)
        return
    if kind == "statement_list":
        for child in node.children:
            _ps_walk(child, segments)
        return
    if kind == "pipeline":
        for child in node.children:
            _ps_walk(child, segments)
        return
    if kind == "pipeline_chain":
        # A chain wraps one ``command`` (or a nested chain); walk into
        # it rather than treating it as the command itself.
        for child in node.children:
            _ps_walk(child, segments)
        return
    if kind == "pipeline_chain_tail":
        # ``&&``/``||`` separator: the next sibling chain is walked via
        # the parent ``pipeline``; nothing to emit here.
        return
    if kind == "command":
        _ps_command(node, segments)
        return
    # Anything else (empty_statement, expressions, ...) contributes
    # nothing at the top level.


def _ps_command(node, segments: list[tuple[list[str], str]]) -> None:
    """Append one PowerShell command's segment (tokens + redirect)."""
    tokens = _ps_command_tokens(node)
    if not tokens:
        return
    segments.append((tokens, _ps_redirect_target(node)))


def segments_from_tree(root_node, shell_kind: str):
    """Extract ``(tokens, redirect_target)`` segments from a shell CST.

    Returns ``None`` when the tree has ERROR/MISSING nodes (the caller
    falls back to a prefix-based key).
    """
    if shell_kind == "posix":
        return _bash_segments(root_node)
    if shell_kind == "powershell":
        return _ps_segments(root_node)
    return None