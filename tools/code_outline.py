"""The `code_outline` tool: a compact structural map of a Python file.

Returns one line per definition -- every class, function, and method --
with its qualified name, kind, and 1-based inclusive line range:

    class SchedulerService (8-17)
    method SchedulerService::run (11-13)
    function helper (20-22)

No signatures, no docstrings, no body text: token economy is the point.
The language is auto-detected from the file extension via the code-tools
foundation's ``language_for_path`` (the registered languages).

Built on the foundation in ``tools/code``: the parse tree comes from the
mtime/size-aware cache (``get_tree``), and syntax errors are reported via
``parse_errors`` while the outline of whatever parsed successfully is
still returned, prefixed with a warning.

Settings (goal 42) are honored via keyword arguments with module-level
defaults:

* ``max_entries`` -- cap on definitions returned
  (``codeOutlineMaxEntries``, default 50).
* ``max_file_size`` -- files above this byte size are not parsed
  (``codeToolsMaxFileSize``, default 1_000_000).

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

TOOL_NAME = "code_outline"

TOOL_SPEC = {
    "type": "function",
    "function": {
        "name": TOOL_NAME,
        "description": (
            "Return a compact structural map of a Python file: every "
            "class, function, and method with its qualified name, kind, "
            "and 1-based inclusive line range, one definition per line "
            "(e.g. 'class SchedulerService (8-17)'). Use this instead of "
            "reading whole files to understand their structure. Files "
            "with syntax errors return a partial outline plus a warning."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "File path relative to the workspace.",
                },
            },
            "required": ["path"],
            "additionalProperties": False,
        },
    },
}

#: Default cap on definitions returned (``codeOutlineMaxEntries``).
DEFAULT_MAX_ENTRIES = 50

#: Default byte-size threshold above which files are not parsed
#: (``codeToolsMaxFileSize``).
DEFAULT_MAX_FILE_SIZE = 1_000_000

def _kind_label(node_type: str, spec):
    """Return the friendly kind label for a node type, or None.

    The mapping comes from the language's ``kind_labels`` registry
    entry; node types not listed (e.g. ``decorated_definition``) have
    no label and are skipped by the outline.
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


def _iter_definitions(root, definition_types):
    """Yield every definition node in the tree, in source order.

    Decorated definitions are unwrapped to their inner function/class
    so the decorator line is not double-counted.
    """
    stack = [root]
    while stack:
        node = stack.pop()
        if node.type == "decorated_definition":
            inner = [
                child
                for child in node.children
                if child.type in ("function_definition", "class_definition")
            ]
            if len(inner) == 1:
                node = inner[0]
            else:
                stack.extend(node.children)
                continue
        if node.type in definition_types:
            yield node
        stack.extend(node.children)


def _collect_entries(tree, spec):
    """Return the outline entries for a parsed tree.

    Each entry is a ``(kind, qualified_name, start_line, end_line)``
    tuple. Decorated definitions are unwrapped to their inner
    function/class so the decorator line is not double-counted.
    """
    definition_types = spec.definition_types
    entries = []
    for node in _iter_definitions(tree.root_node, definition_types):
        name = _definition_name(node)
        if name is None:
            continue
        kind = _kind_label(node.type, spec)
        if kind is None:
            continue
        if kind == "function" and "::" in _qualified_name(
            node, definition_types
        ):
            kind = "method"
        start, end = node_range(node)
        entries.append((start, kind, _qualified_name(node,
                        definition_types), end))
    entries.sort()
    return [(kind, qual, start, end)
            for start, kind, qual, end in entries]


def code_outline(
    path: str,
    workspace: Path,
    max_entries: int | None = None,
    max_file_size: int | None = None,
    default_max_entries: int = DEFAULT_MAX_ENTRIES,
    default_max_file_size: int = DEFAULT_MAX_FILE_SIZE,
    registry=None,
) -> str:
    """Outline ``path`` under ``workspace`` and return a result string.

    ``max_entries`` caps the number of definitions returned;
    ``max_file_size`` is the byte-size threshold above which the file
    is not parsed. When the caller does not supply one, the
    corresponding ``default_*`` value (flowed through from settings)
    is used instead of the module-level default.
    """
    if not path or not path.strip():
        return "error: path must not be empty"
    if max_entries is None:
        max_entries = default_max_entries
    if max_file_size is None:
        max_file_size = default_max_file_size
    if max_entries < 1:
        return "error: max_entries must be at least 1"
    if max_file_size < 1:
        return "error: max_file_size must be at least 1"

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
        size = target.stat().st_size
    except OSError as exc:
        return f"error: could not stat {path}: {exc}"
    if size > max_file_size:
        return (
            f"error: file too large to outline: {path} is {size} bytes "
            f"(limit {max_file_size}). Use read_file with a line range "
            f"instead."
        )

    try:
        tree = get_tree(target, spec)
    except MissingLanguagePackageError as exc:
        return f"error: {exc}"
    except OSError as exc:
        return f"error: could not read {path}: {exc}"

    entries = _collect_entries(tree, spec)

    lines = []
    errors = parse_errors(tree)
    if errors:
        lines.append(
            f"warning: {path} has syntax errors; showing the outline of "
            f"whatever parsed successfully:"
        )
        for line, message in errors:
            lines.append(f"  line {line}: {message}")

    total = len(entries)
    shown = entries[:max_entries]
    for kind, qual, start, end in shown:
        lines.append(f"{kind} {qual} ({start}-{end})")
    if total > len(shown):
        lines.append(
            f"... {total - len(shown)} more definitions not shown "
            f"(cap: {max_entries} entries)."
        )
    if not shown and not errors:
        lines.append("(no definitions found)")
    return "\n".join(lines)