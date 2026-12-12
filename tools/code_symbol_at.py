"""The `code_symbol_at` tool: what definition encloses a line?

Given a 1-based line number, answers "what am I looking at?": the chain
of enclosing definitions (class > method > function) plus the
innermost definition's name, kind, and line range, indented by nesting
depth:

    line 42 is inside:
      class SchedulerService (10-85)
        method SchedulerService::run (23-40)

If the line is not inside any definition (e.g. module-level code), the
result says so explicitly:

    line 5 is module-level code (not inside any definition)

The language is auto-detected from the file extension via the
code-tools foundation's ``language_for_path`` (the registered
languages: currently Python, JavaScript, and Go).
The parse tree comes from the mtime/size-aware cache (``get_tree``);
the enclosing chain is found with ``descendant_for_point_range`` on the
root node, then walking up parents.

Error behavior mirrors ``code_outline`` (goal 34): unsupported
extension, missing file, and syntax errors all produce actionable
messages. Out-of-range lines point at ``code_outline`` for the file's
structure.

This tool is NOT registered in any registry yet; registration is a
separate later goal.
"""

from __future__ import annotations

from pathlib import Path

from tools.code import (
    get_tree,
    language_for_path,
    node_range,
    node_text,
    parse_errors,
)
from tools.code.ts_adapter import MissingLanguagePackageError
from tools.code.ts_languages import (
    UnsupportedLanguageError,
    unsupported_language_message,
)

TOOL_NAME = "code_symbol_at"

TOOL_SPEC = {
    "type": "function",
    "function": {
        "name": TOOL_NAME,
        "description": (
            "Given a file path and a 1-based line number, return the "
            "chain of enclosing definitions (class > method > function) "
            "for that line, indented by nesting depth, with each "
            "definition's kind, qualified name, and line range (e.g. "
            "'method SchedulerService::run (23-40)'). Lines outside any "
            "definition are reported as module-level code. Use this to "
            "turn a stack-trace or test-failure line into instant "
            "context. Language is auto-detected from the extension."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "File path relative to the workspace.",
                },
                "line": {
                    "type": "integer",
                    "description": "1-based line number to inspect.",
                },
            },
            "required": ["path", "line"],
            "additionalProperties": False,
        },
    },
}

def _kind_label(node_type: str, spec):
    """Return the friendly kind label for a node type, or None.

    The mapping comes from the language's ``kind_labels`` registry
    entry; node types not listed have no label and are skipped.
    """
    for ts_type, label in spec.kind_labels:
        if ts_type == node_type:
            return label
    return None


def _definition_name(node):
    """Return the simple name of a definition node, or None.

    Go's ``type_declaration`` has no ``name`` field of its own: the
    name lives on the nested ``type_spec`` child, so descend into it
    before giving up.
    """
    name_node = node.child_by_field_name("name")
    if name_node is None and node.type == "type_declaration":
        for child in node.named_children:
            if child.type == "type_spec":
                name_node = child.child_by_field_name("name")
                if name_node is not None:
                    break
    if name_node is None:
        return None
    return node_text(name_node)


def _receiver_type(node):
    """Return the receiver type name of a Go method, or None."""
    if node.type != "method_declaration":
        return None
    receiver = node.child_by_field_name("receiver")
    if receiver is None:
        return None
    for param in receiver.named_children:
        type_node = param.child_by_field_name("type")
        if type_node is not None:
            return node_text(type_node)
    return None


def _qualified_name(node, definition_types):
    """Build the ``::``-joined chain of enclosing definition names.

    Go methods are prefixed with their receiver type (e.g.
    ``Greeter::Greet``), since Go has no enclosing class to nest them
    in.
    """
    parts = []
    current = node
    while current is not None:
        if current.type in definition_types:
            name = _definition_name(current)
            if name is not None:
                parts.append(name)
            if current.type == "method_declaration":
                recv = _receiver_type(current)
                if recv is not None:
                    parts.append(recv)
        current = current.parent
    return "::".join(reversed(parts))


def _enclosing_definitions(root, line, definition_types):
    """Return the chain of definition nodes enclosing ``line``.

    ``line`` is 1-based. The chain is ordered outermost-first
    (class > method > function). Decorated definitions are unwrapped
    to their inner function/class so the decorator line is not
    reported as a definition.
    """
    node = root.descendant_for_point_range((line - 1, 0), (line - 1, 0))
    chain = []
    current = node
    while current is not None:
        if current.type in definition_types:
            chain.append(current)
        current = current.parent
    chain.reverse()
    # Unwrap decorated definitions to their inner function/class so the
    # decorator line is not reported as a definition. Unwrapping only
    # ever replaces a node with its single inner definition, so the
    # chain stays finite.
    unwrapped = []
    for node in chain:
        if node.type == "decorated_definition":
            inner = [
                child
                for child in node.children
                if child.type in ("function_definition", "class_definition")
            ]
            if len(inner) == 1:
                node = inner[0]
        # A decorated definition's inner node is already in the chain
        # (the walk above collects both); keep only the outer wrapper.
        if unwrapped and unwrapped[-1].type == node.type and \
                unwrapped[-1].start_point == node.start_point:
            continue
        unwrapped.append(node)
    return unwrapped


def code_symbol_at(
    path: str,
    line: int,
    workspace: Path,
    registry=None,
) -> str:
    """Report the definitions enclosing ``line`` in ``path``.

    ``path`` is relative to ``workspace``; ``line`` is 1-based.
    Returns a compact, indented chain of enclosing definitions, or an
    explicit "module-level code" message, or an actionable error.
    """
    if not path or not path.strip():
        return "error: path must not be empty"
    if not isinstance(line, int) or isinstance(line, bool):
        return "error: line must be an integer (1-based)"
    if line < 1:
        return "error: line must be at least 1 (lines are 1-based)"

    target = (workspace / path).resolve()
    try:
        target.relative_to(workspace.resolve())
    except ValueError:
        return f"error: path escapes the workspace: {path}"
    if not target.is_file():
        return f"error: no such file: {path}"

    ext = target.suffix.lower()
    if registry is not None:
        spec = registry.plugin_for_path(target)
        if spec is None:
            return unsupported_language_message(
                TOOL_NAME, ext, registry,
                hint="Use read_file for other file types.")
    else:
        try:
            spec = language_for_path(target)
        except UnsupportedLanguageError:
            return unsupported_language_message(
                TOOL_NAME, ext,
                hint="Use read_file for other file types.")

    try:
        tree = get_tree(target, spec)
    except MissingLanguagePackageError as exc:
        return f"error: {exc}"
    except OSError as exc:
        return f"error: could not read {path}: {exc}"

    total_lines = len(target.read_text(encoding="utf-8",
                                       errors="replace").splitlines())
    if line > total_lines:
        return (
            f"line {line} is beyond the end of the file ({total_lines} "
            f"lines). Use code_outline to see the file's structure."
        )

    definition_types = spec.definition_types
    chain = _enclosing_definitions(tree.root_node, line, definition_types)
    chain = [node for node in chain if _kind_label(node.type, spec)]

    lines = []
    errors = parse_errors(tree)
    if errors:
        lines.append(
            f"warning: {path} has syntax errors; reporting the "
            f"definitions of whatever parsed successfully:"
        )
        for err_line, message in errors:
            lines.append(f"  line {err_line}: {message}")

    if not chain:
        lines.append(
            f"line {line} is module-level code (not inside any definition)"
        )
        return "\n".join(lines)

    lines.append(f"line {line} is inside:")
    for depth, node in enumerate(chain):
        name = _definition_name(node)
        if name is None:
            continue
        kind = _kind_label(node.type, spec)
        if kind is None:
            continue
        qual = _qualified_name(node, definition_types)
        if kind == "function" and "::" in qual:
            kind = "method"
        start, end = node_range(node)
        lines.append(f"{'  ' * (depth + 1)}{kind} {qual} ({start}-{end})")
    return "\n".join(lines)
