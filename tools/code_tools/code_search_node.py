"""The `code_search_node` tool: structural search by curated queries.

Searches the workspace's source files (the registered languages) for
code *by shape, not by text*, using a small set of hand-written
curated Tree-sitter queries (see ``tools/code/ts_queries.py``). There
is deliberately no raw query passthrough: the model picks from a fixed
set of named kinds. The curated kinds are language-aware per plugin:
kinds a language does not support are omitted from its queries dict,
and files in that language are silently skipped for those kinds.

Kinds
-----
``long_function``
    Functions whose body spans at least ``min_lines`` lines
    (default 50). Detail: the body line count.
``bare_except``
    ``except`` clauses with no exception type (``except:``) and/or
    bodies that are only ``pass``. Detail: the source line.
``class_inheriting``
    Classes whose base list contains the name given in ``base``
    (required for this kind). Detail: the matched base.
``todo_comment``
    ``# TODO`` / ``# FIXME`` comments. Detail: the comment text.

Output format: one line per match,
``kind qualified_name path:start-end  detail``, sorted by path then
line, capped at ``max_results`` (``codeSearchNodeMaxResults``, default
20) with a truncation marker reporting the true total.

Design notes:

* ``path`` is optional: restrict the search to one file or directory,
  or omit it to search the whole workspace.
* The walk skips ``__pycache__``, ``.venv``, ``venv``, ``node_modules``,
  ``.git``, ``vendor``, ``vendored``, and ``third_party`` (the same
  exclusion list as ``code_search_def``).
* Files with syntax errors are skipped silently but counted; a note
  reports how many were skipped.
* Every error message includes an actionable next step.

This tool is NOT registered in any registry yet; registration is a
separate later goal.
"""

from __future__ import annotations

from pathlib import Path

from tools.code import get_tree, node_range, node_text, parse_errors, query_nodes
from tools.code.defs import qualified_name
from tools.code.descriptions import supported_languages_text
from tools.code.languages import supported_extensions
from tools.code.ts_adapter import MissingLanguagePackageError
from tools.code.ts_languages import spec_for_path
from tools.code.ts_queries import (
    KINDS,
    TODO_MARKERS,
    valid_kinds_text,
)

TOOL_NAME = "code_search_node"

TOOL_SPEC = {
    "type": "function",
    "short_description": "find code by shape "
                         "(long functions, bare excepts, TODOs)",
    "nudge_section": "code",
    "function": {
        "name": TOOL_NAME,
        "description": (
            f"Search source files ({supported_languages_text()}) for "
            f"code by shape (structural search) using curated queries. "
            f"Kinds: 'long_function' (functions whose body spans at "
            f"least 'min_lines' lines, default 50), 'bare_except' "
            f"(except clauses with no exception type and/or bodies that "
            f"are only pass), 'class_inheriting' (classes inheriting "
            f"from the name given in 'base', required for this kind), "
            f"'todo_comment' (# TODO / # FIXME comments). Kinds not "
            f"supported by a file's language are silently skipped. "
            f"Returns one line per match: 'kind qualified_name "
            f"path:start-end detail', sorted by path then line. "
            f"Optionally restrict the search to one file or directory "
            f"via 'path'; omit it to search the whole workspace."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "kind": {
                    "type": "string",
                    "enum": list(KINDS),
                    "description": (
                        "Which curated query to run: long_function, "
                        "bare_except, class_inheriting, or todo_comment."
                    ),
                },
                "path": {
                    "type": "string",
                    "description": (
                        "Optional file or directory path relative to the "
                        "workspace to restrict the search. Omit to search "
                        "the whole workspace."
                    ),
                },
                "min_lines": {
                    "type": "integer",
                    "description": (
                        "For kind 'long_function': minimum body length in "
                        "lines (default 50). Ignored for other kinds."
                    ),
                },
                "base": {
                    "type": "string",
                    "description": (
                        "For kind 'class_inheriting': the base class name "
                        "to search for (required for this kind)."
                    ),
                },
            },
            "required": ["kind"],
            "additionalProperties": False,
        },
    },
}

#: Default cap on matches returned (``codeSearchNodeMaxResults``).
DEFAULT_MAX_RESULTS = 20

#: Default minimum body length for ``long_function``.
DEFAULT_MIN_LINES = 50

#: Directories that are never walked (same list as ``code_search_def``).
EXCLUDED_DIRS = {
    "__pycache__",
    ".venv",
    "venv",
    "node_modules",
    ".git",
    "vendor",
    "vendored",
    "third_party",
}


def _iter_source_files(root: Path, registry=None):
    """Yield every registered-language file under ``root``.

    Walks once per extension the workspace allows: ``registry``
    (a ``WorkspaceLanguageRegistry``) when given, otherwise
    every extension in the global plugin registry
    (``supported_extensions()``, currently ``.py``, ``.js``, and ``.go``).
    Excluded dirs are skipped; files whose extension is not available
    are never yielded.
    """
    seen = set()
    extensions = (registry.supported_extensions() if registry is not None
                  else supported_extensions())
    for ext in extensions:
        for path in root.rglob(f"*{ext}"):
            if path in seen:
                continue
            seen.add(path)
            if any(part in EXCLUDED_DIRS for part in path.parts):
                continue
            yield path


def _statement_children(node):
    """Return the statement children of a block node (no braces)."""
    return [
        child
        for child in node.children
        if child.type not in ("{", "}")
    ]


def _except_detail(node):
    """Classify an ``except_clause`` (Python) or ``catch_clause`` (JS).

    Returns ``(is_bare, is_pass_only, detail)`` where ``is_bare`` means
    the clause has no exception type and ``is_pass_only`` means its
    body is exactly one ``pass`` (Python) / ``return null;`` (JS)
    statement.
    """
    is_js = node.type == "catch_clause"
    is_bare = True
    body = None
    for child in node.children:
        if child.type in ("block", "statement_block"):
            body = child
        elif child.type not in ("except", ":", "catch", "(", ")"):
            is_bare = False
    is_pass_only = False
    if body is not None:
        stmts = _statement_children(body)
        if len(stmts) == 1:
            if stmts[0].type == "pass_statement":
                is_pass_only = True
            elif is_js and stmts[0].type == "return_statement":
                is_pass_only = node_text(stmts[0]).strip() == "return null;"
    start, _ = node_range(node)
    keyword = "catch" if is_js else "except"
    detail = f"{keyword}:" if is_bare else f"{keyword} <type>:"
    if is_pass_only:
        detail += " body is pass"
    return is_bare, is_pass_only, f"line {start}: {detail}"


def _search_file(path: Path, kind: str, base: str | None,
                 min_lines: int, spec):
    """Return ``(matches, skipped)`` for one file.

    ``matches`` is a list of ``(qualified_name, start, end, detail)``
    tuples; ``skipped`` is True when the file has syntax errors or
    cannot be read (it is then skipped silently but counted by the
    caller).
    """
    try:
        tree = get_tree(path, spec)
    except (MissingLanguagePackageError, OSError, UnicodeDecodeError):
        return [], True
    if parse_errors(tree):
        return [], True

    query = spec.queries().get(kind)
    if query is None:
        # This language has no query for this kind: skip silently.
        return [], False

    definition_types = spec.definition_types
    matches = []
    for _, captures in query_nodes(tree, query):
        if kind == "long_function":
            name_node = captures["name"][0]
            body_node = captures["body"][0]
            start, end = node_range(body_node)
            length = end - start + 1
            if length < min_lines:
                continue
            qual = qualified_name(name_node, definition_types)
            matches.append((qual, start, end, f"{length} lines"))
        elif kind == "bare_except":
            exc_node = captures["exc"][0]
            is_bare, is_pass_only, detail = _except_detail(exc_node)
            if not (is_bare or is_pass_only):
                continue
            qual = qualified_name(exc_node, definition_types)
            start, end = node_range(exc_node)
            matches.append((qual, start, end, detail))
        elif kind == "class_inheriting":
            name_node = captures["name"][0]
            base_node = captures["base"][0]
            if node_text(base_node) != base:
                continue
            qual = qualified_name(name_node, definition_types)
            start, end = node_range(name_node)
            matches.append((qual, start, end, f"base: {base}"))
        elif kind == "todo_comment":
            comment_node = captures["comment"][0]
            text = node_text(comment_node)
            if not any(marker in text for marker in TODO_MARKERS):
                continue
            qual = qualified_name(comment_node, definition_types)
            start, end = node_range(comment_node)
            snippet = text.strip()
            if len(snippet) > 60:
                snippet = snippet[:57] + "..."
            matches.append((qual, start, end, snippet))
    return matches, False


def code_search_node(
    kind: str,
    workspace: Path,
    path: str | None = None,
    min_lines: int | None = None,
    base: str | None = None,
    max_results: int | None = None,
    default_max_results: int = DEFAULT_MAX_RESULTS,
    registry=None,
) -> str:
    """Run the curated query ``kind`` and return a result string.

    ``path`` optionally restricts the search to one file or directory
    under ``workspace``. ``min_lines`` applies to ``long_function``
    (default 50); ``base`` is required for ``class_inheriting``.
    ``max_results`` caps the number of matches returned; when the
    caller does not supply one, ``default_max_results`` (flowed
    through from settings) is used instead of the module-level default.
    """
    if kind not in KINDS:
        return (
            f"Unknown kind '{kind}'. Valid kinds: {valid_kinds_text()}."
        )
    if kind == "class_inheriting":
        if base is None or not base.strip():
            return (
                "kind 'class_inheriting' requires the 'base' parameter "
                "(the class name to search for)."
            )
        base = base.strip()
    if min_lines is None:
        min_lines = DEFAULT_MIN_LINES
    if min_lines < 1:
        return "error: min_lines must be at least 1"
    if max_results is None:
        max_results = default_max_results
    if max_results < 1:
        return "error: max_results must be at least 1"

    workspace = workspace.resolve()
    if path is None or not path.strip():
        roots = [workspace]
    else:
        target = (workspace / path.strip()).resolve()
        try:
            target.relative_to(workspace)
        except ValueError:
            return f"error: path escapes the workspace: {path}"
        if target.is_file():
            roots = [target]
        elif target.is_dir():
            roots = [target]
        else:
            return f"error: no such file or directory: {path}"

    results = []
    skipped = 0
    for root in roots:
        if root.is_file():
            spec = (registry.plugin_for_path(root) if registry is not None
                    else spec_for_path(root))
            files = [(root, spec)]
        else:
            files = [
                (file_path,
                 registry.plugin_for_path(file_path)
                 if registry is not None else spec_for_path(file_path))
                for file_path in _iter_source_files(root, registry)
            ]
        for file_path, spec in files:
            if spec is None:
                continue
            matches, was_skipped = _search_file(
                file_path, kind, base, min_lines, spec
            )
            if was_skipped:
                skipped += 1
                continue
            rel = file_path.relative_to(workspace).as_posix()
            for qual, start, end, detail in matches:
                results.append((rel, start, end, qual, detail))
    results.sort(key=lambda item: (item[0], item[1]))

    lines = []
    total = len(results)
    shown = results[:max_results]
    for rel, start, end, qual, detail in shown:
        lines.append(f"{kind} {qual} {rel}:{start}-{end}  {detail}")
    if total > len(shown):
        lines.append(
            f"... {total - len(shown)} more matches not shown "
            f"(cap: {max_results} results)."
        )
    if skipped:
        lines.append(f"Skipped {skipped} file(s) with syntax errors.")

    if not lines:
        return (
            f"No matches for kind '{kind}'. Try a different kind or "
            f"widen the path."
        )
    return "\n".join(lines)
