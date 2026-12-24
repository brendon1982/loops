"""The `code_edit_node` tool: replace a syntactic unit by handle.

Resolves the node handle ``(path, node_type, qualified_name)`` against
a freshly-read file, splices ``new_text`` in place of the whole node
(including its ``def``/``class`` line), validates the result, writes
the file back as UTF-8, and invalidates the parser cache for that path.

Design notes:

* Single-node edits only -- no batch mode in v1.
* ``node_type`` is one of ``class``, ``function``, or ``method``
  (the friendly labels used by ``code_outline``); ``method`` means a
  ``function_definition`` whose qualified name contains ``::``.
* ``new_text`` replaces the ENTIRE node, not just its body.
* Dry-run mode (``dry_run=True``, or the default when the
  ``codeToolsDryRunDefault`` setting is on) reports what would change
  without writing.
* ``new_text`` is capped at ``codeEditNodeMaxReplacements`` lines
  (default 50) to prevent accidental massive pastes.
* Validation before writing (all must pass or nothing is written):
  the resolved node's type matches ``node_type``, the spliced source
  parses without syntax errors, and the file is UTF-8 decodable.
* Every error message includes an actionable next step.

This tool is NOT registered in any registry yet; registration is a
separate later goal.
"""

from __future__ import annotations

from pathlib import Path

from tools.code import (
    HandleResolutionError,
    invalidate,
    language_for_path,
    node_range,
    parse_errors,
    parse_source,
)
from tools.code.defs import definition_name, iter_definitions, qualified_name
from tools.code.ts_adapter import MissingLanguagePackageError
from tools.code.ts_languages import (
    UnsupportedLanguageError,
    unsupported_language_message,
)

TOOL_NAME = "code_edit_node"

TOOL_SPEC = {
    "type": "function",
    "short_description": "replace a whole "
                         "function/class by its handle",
    "nudge_section": "code",
    "function": {
        "name": TOOL_NAME,
        "description": (
            "Replace a whole syntactic unit (function, method, or "
            "class) identified by its handle, not by exact text "
            "matching. 'qualified_name' is the '::'-joined chain, e.g. "
            "'SchedulerService::run' or 'standalone'. 'new_text' is "
            "the replacement source for the ENTIRE node (including "
            "its def/class line). The replacement is validated by "
            "parsing the resulting file; a broken file is never "
            "written. Set 'dry_run' to preview without writing."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": (
                        "File to edit, relative to the workspace."
                    ),
                },
                "node_type": {
                    "type": "string",
                    "enum": ["class", "function", "method"],
                    "description": "Kind of the node to replace.",
                },
                "qualified_name": {
                    "type": "string",
                    "description": (
                        "The '::'-joined handle chain, e.g. "
                        "'SchedulerService::run' or 'standalone'."
                    ),
                },
                "new_text": {
                    "type": "string",
                    "description": (
                        "Replacement source for the whole node, "
                        "including its def/class line."
                    ),
                },
                "dry_run": {
                    "type": "boolean",
                    "description": (
                        "Report what would change without writing. "
                        "Defaults to the codeToolsDryRunDefault "
                        "setting (false)."
                    ),
                },
            },
            "required": ["path", "node_type", "qualified_name",
                         "new_text"],
            "additionalProperties": False,
        },
    },
}

#: Default cap on lines in ``new_text`` (``codeEditNodeMaxReplacements``).
DEFAULT_MAX_REPLACEMENT_LINES = 50

#: Friendly node_type -> (tree-sitter node type, must-be-method), for
#: Python. Other languages derive their mapping from the registry's
#: ``kind_labels`` (see ``_node_types_for``).
_NODE_TYPES = {
    "class": ("class_definition", False),
    "function": ("function_definition", False),
    "method": ("function_definition", True),
}

def _friendly_kind(node_type: str, qual: str) -> str:
    """Return the friendly kind label for a definition node type."""
    if node_type == "class_definition":
        return "class"
    return "method" if "::" in qual else "function"


def _all_handles(source: bytes, spec):
    """Return the sorted ``"node_type::qualified_name"`` handle list.

    ``spec`` is the ``LanguagePlugin`` of the file the source came from.
    """
    definition_types = spec.definition_types
    tree = parse_source(source, spec)
    handles = set()
    for node in iter_definitions(tree.root_node, definition_types):
        name = definition_name(node)
        if name is None:
            continue
        qual = qualified_name(node, definition_types)
        handles.add(f"{node.type}::{qual}")
    return sorted(handles)


def _node_types_for(spec):
    """Return the friendly node_type -> (ts types, must-be-method) map.

    The map has a single entry per friendly node type. The value's
    first element is always a tuple of ts node types (``_resolve``
    matches any of them), the second is whether the resolved node must
    carry ``::`` in its qualified name.

    Python uses the fixed ``_NODE_TYPES`` map. For other languages the
    map is derived from the registry's ``kind_labels``:

    * ``method`` covers every ts type labelled ``method`` or
      ``constructor`` (a C# constructor's qualified name --
      ``Class::Class`` -- already carries ``::``), and requires ``::``
      in the qualified name.
    * ``class`` covers every ts type labelled ``class``, since a
      language may have several class-like types (Rust:
      ``impl_item``/``struct_item``/``trait_item``; C#:
      ``class_declaration``/``interface_declaration``/
      ``struct_declaration``).
    * ``function`` is the first ts type with any other label; a
      language with no function label (Rust, C#: everything top-level
      is a type) falls back to its first class label.
    """
    if spec.package == "tree_sitter_python":
        return {
            label: ((ts_type,), must_be_method)
            for label, (ts_type, must_be_method) in _NODE_TYPES.items()
        }
    by_label = {}
    for ts_type, label in spec.kind_labels:
        by_label.setdefault(label, []).append(ts_type)
    method_types = by_label.get("method", []) + \
        by_label.get("constructor", [])
    class_types = by_label.get("class", [])
    function_types = [
        ts_type for label, types in by_label.items()
        if label not in ("class", "method", "constructor")
        for ts_type in types
    ]
    mapping = {}
    if method_types:
        mapping["method"] = (tuple(method_types), True)
    if class_types:
        mapping["class"] = (tuple(class_types), False)
    if function_types:
        mapping["function"] = (function_types[0], False)
    elif class_types:
        # No function label (Rust, C#): ``function`` resolves to the
        # first class label so the friendly type works everywhere.
        mapping["function"] = (class_types[0], False)
    return mapping


def _resolve(source: bytes, spec, node_type: str, node_qual: str):
    """Resolve the handle in ``source``.

    ``spec`` is the ``LanguagePlugin`` of the file the source came from.
    Returns ``(node, tree)``. Raises ``HandleResolutionError`` with an
    actionable message (ambiguity lists the conflicting lines; not
    found lists the handles that DO exist).
    """
    definition_types = spec.definition_types
    tree = parse_source(source, spec)
    ts_types, must_be_method = _node_types_for(spec)[node_type]
    matches = []
    for node in iter_definitions(tree.root_node, definition_types):
        if node.type not in ts_types:
            continue
        qual = qualified_name(node, definition_types)
        if qual != node_qual:
            continue
        if must_be_method and "::" not in qual:
            continue
        matches.append(node)
    if not matches:
        raise HandleResolutionError(
            f"No '{node_type} {node_qual}' in this file. Use code_outline "
            f"to see the file's structure.",
            available=_all_handles(source, spec),
        )
    if len(matches) > 1:
        lines = ", ".join(str(node_range(node)[0]) for node in matches)
        raise HandleResolutionError(
            f"Handle '{node_qual}' matches {len(matches)} definitions "
            f"(lines {lines}). Use code_outline to inspect, or rename "
            f"one first."
        )
    return matches[0], tree


def offset_of_row(lines, row: int, col: int) -> int:
    """Return the byte offset of ``(row, col)`` in ``lines`` (0-based row).

    Shared with ``code_wrap_node``; additive helper.
    """
    return sum(len(line) for line in lines[:row]) + col


def splice_range(source: bytes, start_row: int, start_col: int,
                 end_row: int, end_col: int, new_text: str) -> bytes:
    """Return ``source`` with the byte range replaced by ``new_text``.

    Positions are 0-based ``(row, col)`` points. The trailing newline of
    the replaced region is preserved so the splice never glues the next
    line onto the replacement. Shared with ``code_wrap_node``;
    additive helper.
    """
    lines = source.splitlines(keepends=True)
    start = offset_of_row(lines, start_row, start_col)
    end = offset_of_row(lines, end_row, end_col)
    # Preserve the newline that terminated the node's last line, if any.
    trailing = ""
    if end < len(source) and source[end:end + 1] == b"\n":
        trailing = "\n"
    replacement = new_text
    if replacement and not replacement.endswith("\n"):
        replacement += "\n"
    return source[:start] + replacement.encode("utf-8") + trailing.encode(
        "utf-8") + source[end:]


def _splice(source: bytes, node, new_text: str) -> bytes:
    """Return ``source`` with ``node``'s byte range replaced by ``new_text``.

    The replacement covers the whole node (including its def/class
    line). The trailing newline of the replaced region is preserved so
    the splice never glues the next line onto the replacement.
    """
    start_row, start_col = node.start_point
    end_row, end_col = node.end_point
    return splice_range(source, start_row, start_col, end_row, end_col,
                        new_text)


def code_edit_node(
    path: str,
    node_type: str,
    qualified_name: str,
    new_text: str,
    workspace: Path,
    dry_run: bool | None = None,
    default_dry_run: bool = False,
    max_replacement_lines: int | None = None,
    default_max_replacement_lines: int = DEFAULT_MAX_REPLACEMENT_LINES,
    registry=None,
) -> str:
    """Replace the node ``qualified_name`` in ``path`` with ``new_text``.

    ``path`` is relative to ``workspace``. ``dry_run`` reports what
    would change without writing; when the caller does not supply one,
    ``default_dry_run`` (flowed through from the
    ``codeToolsDryRunDefault`` setting) is used. ``new_text`` is capped
    at ``max_replacement_lines`` lines (``codeEditNodeMaxReplacements``).
    """
    if not path or not path.strip():
        return "error: path must not be empty"
    if node_type not in _NODE_TYPES:
        return (
            f"error: node_type must be one of "
            f"{', '.join(repr(k) for k in _NODE_TYPES)}, got "
            f"{node_type!r}."
        )
    if not qualified_name or not qualified_name.strip():
        return (
            "error: qualified_name must not be empty. Pass the "
            "'::'-joined chain, e.g. 'SchedulerService::run'."
        )
    if new_text is None:
        return "error: new_text must not be None"
    if max_replacement_lines is None:
        max_replacement_lines = default_max_replacement_lines
    if max_replacement_lines < 1:
        return "error: max_replacement_lines must be at least 1"
    if dry_run is None:
        dry_run = default_dry_run

    new_lines = new_text.splitlines()
    if len(new_lines) > max_replacement_lines:
        return (
            f"error: new_text has {len(new_lines)} lines, over the cap "
            f"of {max_replacement_lines} (codeEditNodeMaxReplacements). "
            f"Split the edit into smaller single-node edits."
        )

    target = (workspace / path.strip()).resolve()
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
                hint="Use edit_file for other file types.")
    else:
        try:
            spec = language_for_path(target)
        except UnsupportedLanguageError:
            return unsupported_language_message(
                TOOL_NAME, ext,
                hint="Use edit_file for other file types.")

    node_types = _node_types_for(spec)
    if node_type not in node_types:
        return (
            f"error: node_type must be one of "
            f"{', '.join(repr(k) for k in node_types)}, got "
            f"{node_type!r}."
        )

    try:
        source = target.read_bytes()
    except OSError as exc:
        return f"error: could not read {path}: {exc}"
    try:
        source.decode("utf-8")
    except UnicodeDecodeError as exc:
        return (
            f"error: {path} is not valid UTF-8 ({exc}). The file was "
            f"NOT modified. Convert it to UTF-8 first."
        )

    try:
        node, tree = _resolve(source, spec, node_type, qualified_name)
    except MissingLanguagePackageError as exc:
        return f"error: {exc}"
    except HandleResolutionError as exc:
        return f"error: {exc}"

    start, end = node_range(node)
    old_line_count = end - start + 1
    new_source = _splice(source, node, new_text)

    # Validate the spliced source before anything is written.
    errors = parse_errors(parse_source(new_source, spec))
    if errors:
        first_line, message = errors[0]
        return (
            f"error: Replacement text has syntax errors near line "
            f"{first_line} ({message}). The file was NOT modified. Fix "
            f"new_text and retry."
        )

    # A spliced file can still parse cleanly while the target node has
    # silently vanished: orphaned code merges into a neighbouring
    # definition as unreachable-but-valid statements, so the parse check
    # above does not catch it. Re-resolve the handle in the replacement
    # and require it to still define exactly one node.
    try:
        _resolve(new_source, spec, node_type, qualified_name)
    except HandleResolutionError as exc:
        return (
            f"error: new_text does not define '{node_type} "
            f"{qualified_name}'. {exc} The file was NOT modified. "
            f"new_text must replace the ENTIRE node, including its "
            f"def/class line.")

    new_total_lines = len(new_source.decode("utf-8").splitlines())
    summary = (
        f"Replaced '{qualified_name}' (was lines {start}-{end}, "
        f"{old_line_count} lines) with {len(new_lines)} lines. "
        f"File now has {new_total_lines} lines."
    )
    if dry_run:
        return f"[dry-run] {summary} The file was NOT modified."

    target.write_bytes(new_source)
    invalidate(target)
    return summary
