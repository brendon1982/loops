"""The `code_wrap_node` tool: structural wrapping transforms by handle.

Applies a mechanical structural transform to a syntactic unit
identified by its handle ``(path, node_type, qualified_name)``:

* ``try_except`` -- wrap the node's body in a ``try:`` block with a
  configurable ``except`` clause. The default handler body is
  ``raise`` (re-raise), so the wrap is behavior-preserving unless the
  model edits the handler afterwards.
* ``decorator`` -- add a decorator line above the ``def`` line at the
  node's indentation.

Design notes:

* ``node_type`` is one of ``function`` or ``method`` (v1 wraps
  definitions, not classes).
* Handle resolution mirrors ``code_edit_node`` (goal 38): fresh read,
  ambiguity rejection, actionable not-found errors listing available
  handles.
* Validation before writing: the transformed source must parse cleanly
  (errors are reported with line numbers and the file is NOT modified).
* Indentation: the wrapped body is re-indented by exactly the node's
  own body indentation (the column of the first body statement), so
  nesting at any depth is preserved.
* Dry-run mode (``dry_run=True``, or the default when the
  ``codeToolsDryRunDefault`` setting is on) reports what would change
  without writing.
* Every error message includes an actionable next step.

This tool is NOT registered in any registry yet; registration is a
separate later goal.
"""

from __future__ import annotations

import ast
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
from tools.code.ts_languages import (
    LANGUAGES,
    UnsupportedLanguageError,
    supported_extensions_text,
)
from tools.code_edit_node import _NODE_TYPES, _resolve, splice_range

TOOL_NAME = "code_wrap_node"

TOOL_SPEC = {
    "type": "function",
    "function": {
        "name": TOOL_NAME,
        "description": (
            "Apply a structural transform to a function or method "
            "identified by its handle, not by exact text matching. "
            "'qualified_name' is the '::'-joined chain, e.g. "
            "'SchedulerService::run'. 'transform' is 'try_except' "
            "(wrap the body in try/except for Python or try/catch for "
            "JavaScript; optional 'except_clause', default 'Exception' "
            "for Python or 'e' for JavaScript, handler body is 'raise' "
            "for Python or 'throw e;' for JavaScript) or 'decorator' "
            "(Python-only; add a decorator line; required 'decorator', "
            "e.g. '@staticmethod'). The result is validated by "
            "parsing; a broken file is never written. Set 'dry_run' to "
            "preview without writing."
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
                    "enum": ["function", "method"],
                    "description": "Kind of the node to transform.",
                },
                "qualified_name": {
                    "type": "string",
                    "description": (
                        "The '::'-joined handle chain, e.g. "
                        "'SchedulerService::run' or 'standalone'."
                    ),
                },
                "transform": {
                    "type": "string",
                    "enum": ["try_except", "decorator"],
                    "description": "The structural transform to apply.",
                },
                "except_clause": {
                    "type": "string",
                    "description": (
                        "Exception type(s) for 'try_except', e.g. "
                        "'ValueError' or '(ValueError, TypeError)'. "
                        "Default: 'Exception'. For JavaScript, this "
                        "maps to the catch parameter name, e.g. 'e' or "
                        "'err'. Default: 'e'."
                    ),
                },
                "decorator": {
                    "type": "string",
                    "description": (
                        "Decorator expression for 'decorator', e.g. "
                        "'@staticmethod' or '@cache'."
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
                         "transform"],
            "additionalProperties": False,
        },
    },
}

#: Transforms available in v1.
_TRANSFORMS = ("try_except", "decorator")

#: Default exception type for the ``try_except`` transform.
DEFAULT_EXCEPT_CLAUSE = "Exception"

#: Default handler body: re-raise, so the wrap is behavior-preserving.
DEFAULT_HANDLER_BODY = "raise"

#: Default catch parameter name for the JS ``try_except`` transform.
DEFAULT_JS_CATCH_PARAM = "e"

#: Default JS handler body: re-throw, so the wrap is behavior-preserving.
DEFAULT_JS_HANDLER_BODY = "throw e;"

#: Error returned when ``decorator`` is requested on a non-Python file.
DECORATOR_NOT_SUPPORTED_JS = (
    "Decorators are not supported in JavaScript. Use code_edit_node to "
    "add wrapper logic manually."
)


def _wrap_try_except(source: bytes, node, except_clause: str) -> bytes:
    """Wrap ``node``'s body in ``try:`` / ``except <clause>: raise``.

    Returns the new source bytes. Raises ``ValueError`` with an
    actionable message when the node has no body to wrap.
    """
    block = node.child_by_field_name("body")
    if block is None or block.named_child_count == 0:
        raise ValueError(
            f"The node has no body statements to wrap. Use code_outline "
            f"to inspect the node, or edit it with code_edit_node."
        )
    if block.start_point[0] == node.start_point[0]:
        raise ValueError(
            "The node's body is on the same line as its 'def' (a one-line "
            "definition). code_wrap_node cannot wrap it; use "
            "code_edit_node to rewrite the node."
        )
    # The ``try:``/``except`` lines sit at the body block's own
    # indentation (the first body statement's column), NOT the ``def``
    # line's column -- otherwise ``try:`` would land outside the
    # function body. The wrapped body shifts one level in from there,
    # so nesting at any depth is preserved.
    indent = " " * block.start_point[1]
    body_indent = " " * (block.start_point[1] + 4)
    lines = source.splitlines(keepends=True)

    def offset_of(row: int, col: int) -> int:
        return sum(len(line) for line in lines[:row]) + col

    # Splice at the start of the block's first LINE (column 0), not at
    # the first statement: the prefix then ends with the ``def`` line's
    # newline, so ``try:`` lands exactly at the def's indentation.
    splice_at = offset_of(block.start_point[0], 0)
    body_start = offset_of(block.start_point[0], block.start_point[1])
    body_end = offset_of(block.end_point[0], block.end_point[1])
    body_text = source[body_start:body_end].decode("utf-8")

    # Re-indent the body by one level. The first body line starts at
    # the block's column (no leading whitespace in ``body_text``), so
    # it gets its implicit original indent (the block's column) plus
    # one level; later lines already carry their original indentation,
    # so they shift by exactly one level. Blank lines stay blank. The
    # block's end point excludes the terminating newline, so a newline
    # is always appended after the body.
    first_line_indent = " " * (block.start_point[1] + 4)
    body_lines = body_text.splitlines()
    reindented_lines = []
    for i, line in enumerate(body_lines):
        if not line.strip():
            reindented_lines.append(line)
        elif i == 0:
            reindented_lines.append(first_line_indent + line)
        else:
            reindented_lines.append("    " + line)
    reindented = "\n".join(reindented_lines) + "\n"

    wrapped = (
        f"{indent}try:\n"
        f"{reindented}"
        f"{indent}except {except_clause}:\n"
        f"{body_indent}{DEFAULT_HANDLER_BODY}\n"
    )
    # The block's end point sits at the last character of the last
    # statement (tree-sitter excludes the terminating newline), so
    # extend the replaced region to include that newline; the wrapped
    # text already ends with one.
    if body_end < len(source) and source[body_end:body_end + 1] == b"\n":
        body_end += 1
    return source[:splice_at] + wrapped.encode("utf-8") + source[body_end:]


def _wrap_try_except_js(source: bytes, node, catch_param: str) -> bytes:
    """Wrap ``node``'s body in ``try { ... } catch (<param>) { ... }``.

    ``catch_param`` is the catch parameter name (default ``"e"``).
    The default handler body re-throws (``throw e;``), so the wrap is
    behavior-preserving unless the model edits the handler afterwards.

    Returns the new source bytes. Raises ``ValueError`` with an
    actionable message when the node has no body to wrap.
    """
    block = node.child_by_field_name("body")
    if block is None or block.named_child_count == 0:
        raise ValueError(
            f"The node has no body statements to wrap. Use code_outline "
            f"to inspect the node, or edit it with code_edit_node."
        )
    # The ``try {`` line sits one level in from the block's own
    # indentation, and the wrapped body shifts one more level in, so
    # nesting at any depth is preserved. The block's own indentation
    # is the closing ``}``'s column (the ``{`` on the signature line
    # sits one level deeper than that).
    first_stmt = block.named_children[0]
    brace_col = block.end_point[1]
    indent = " " * (brace_col + 4)
    body_indent = " " * (brace_col + 8)
    # The replaced region spans the statements only: from the first
    # statement's start to the last statement's end. The block's own
    # end point includes the closing ``}``, which must NOT be replaced
    # (the wrapped text ends with the catch block's ``}``).
    last_stmt = block.named_children[-1]
    lines = source.splitlines(keepends=True)

    def offset_of(row: int, col: int) -> int:
        return sum(len(line) for line in lines[:row]) + col

    # Splice at the first statement's start (after the ``{`` on the
    # signature line): the prefix keeps the signature line intact, and
    # ``try {`` lands exactly at the body's indentation. The replaced
    # region runs to the END of the last statement (NOT the block's
    # end, which includes the closing ``}``); the wrapped text
    # reproduces that ``}`` as the catch block's closing ``}``.
    body_start = offset_of(first_stmt.start_point[0], first_stmt.start_point[1])
    splice_at = body_start
    body_end = offset_of(last_stmt.end_point[0], last_stmt.end_point[1])
    body_text = source[body_start:body_end].decode("utf-8")

    # Re-indent the body by one level. The first body line starts at
    # the first statement's column (no leading whitespace in
    # ``body_text``), so it gets its implicit original indent (the
    # first statement's column) plus one level; later lines already
    # carry their original indentation, so they shift by exactly one
    # level. Blank lines stay blank. The block's end point excludes
    # the terminating newline, so a newline is always appended after
    # the body.
    first_line_indent = " " * (brace_col + 8)
    body_lines = body_text.splitlines()
    reindented_lines = []
    for i, line in enumerate(body_lines):
        if not line.strip():
            reindented_lines.append(line)
        elif i == 0:
            reindented_lines.append(first_line_indent + line)
        else:
            reindented_lines.append("    " + line)
    reindented = "\n".join(reindented_lines) + "\n"

    wrapped = (
        f"{indent}try {{\n"
        f"{reindented}"
        f"{indent}}} catch ({catch_param}) {{\n"
        f"{body_indent}{DEFAULT_JS_HANDLER_BODY}\n"
        f"{indent}}}\n"
    )
    # The last statement's end point sits at its last character
    # (tree-sitter excludes the terminating newline), so extend the
    # replaced region to include that newline; the wrapped text
    # already ends with one.
    if body_end < len(source) and source[body_end:body_end + 1] == b"\n":
        body_end += 1
    return source[:splice_at] + wrapped.encode("utf-8") + source[body_end:]


def _wrap_decorator(source: bytes, node, decorator: str) -> bytes:
    """Insert ``decorator`` above the node's ``def`` line.

    Returns the new source bytes. Raises ``ValueError`` when the node
    is already decorated (v1 does not stack decorators).
    """
    parent = node.parent
    if parent is not None and parent.type == "decorated_definition":
        raise ValueError(
            f"The node is already decorated. code_wrap_node does not "
            f"stack decorators in v1; use code_edit_node to replace the "
            f"whole node with the decorator included."
        )
    decorator = decorator.strip()
    if not decorator.startswith("@"):
        raise ValueError(
            f"decorator must start with '@', got {decorator!r}. Pass the "
            f"full decorator expression, e.g. '@staticmethod'."
        )
    indent = " " * node.start_point[1]
    lines = source.splitlines(keepends=True)
    insert_at = sum(len(line) for line in lines[:node.start_point[0]])
    new_line = f"{indent}{decorator}\n".encode("utf-8")
    return source[:insert_at] + new_line + source[insert_at:]


def code_wrap_node(
    path: str,
    node_type: str,
    qualified_name: str,
    transform: str,
    workspace: Path,
    except_clause: str | None = None,
    decorator: str | None = None,
    dry_run: bool | None = None,
    default_dry_run: bool = False,
) -> str:
    """Apply ``transform`` to the node ``qualified_name`` in ``path``.

    ``path`` is relative to ``workspace``. ``dry_run`` reports what
    would change without writing; when the caller does not supply one,
    ``default_dry_run`` (flowed through from the
    ``codeToolsDryRunDefault`` setting) is used.
    """
    if not path or not path.strip():
        return "error: path must not be empty"
    if node_type not in ("function", "method"):
        return (
            f"error: node_type must be 'function' or 'method' (v1 wraps "
            f"definitions, not classes), got {node_type!r}. For a class, "
            f"use code_edit_node."
        )
    if not qualified_name or not qualified_name.strip():
        return (
            "error: qualified_name must not be empty. Pass the "
            "'::'-joined chain, e.g. 'SchedulerService::run'."
        )
    if transform not in _TRANSFORMS:
        return (
            f"error: transform must be one of "
            f"{', '.join(repr(t) for t in _TRANSFORMS)}, got "
            f"{transform!r}."
        )
    if dry_run is None:
        dry_run = default_dry_run

    target = (workspace / path.strip()).resolve()
    try:
        target.relative_to(workspace.resolve())
    except ValueError:
        return f"error: path escapes the workspace: {path}"
    if not target.is_file():
        return f"error: no such file: {path}"

    try:
        spec = language_for_path(target)
    except UnsupportedLanguageError:
        supported = supported_extensions_text()
        ext = target.suffix.lower()
        return (
            f"error: Unsupported file type '{ext}'. code_wrap_node "
            f"supports: {supported}. Use edit_file for other file types."
        )

    if transform == "try_except":
        if except_clause is None:
            except_clause = (
                DEFAULT_JS_CATCH_PARAM
                if spec.extension == ".js"
                else DEFAULT_EXCEPT_CLAUSE
            )
        except_clause = except_clause.strip()
        if not except_clause:
            if spec.extension == ".js":
                return (
                    "error: except_clause must not be empty. For "
                    "JavaScript, except_clause maps to the catch "
                    "parameter name, e.g. 'e' or 'err'."
                )
            return (
                "error: except_clause must not be empty. Pass an "
                "exception type, e.g. 'ValueError' or "
                "'(ValueError, TypeError)'."
            )
    else:  # decorator
        if spec.extension == ".js":
            return f"error: {DECORATOR_NOT_SUPPORTED_JS}"
        if decorator is None or not decorator.strip():
            return (
                "error: the 'decorator' transform requires a 'decorator' "
                "parameter, e.g. '@staticmethod' or '@cache'."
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
    except HandleResolutionError as exc:
        return f"error: {exc}"

    start, end = node_range(node)
    try:
        if transform == "try_except":
            if spec.extension == ".js":
                new_source = _wrap_try_except_js(source, node, except_clause)
            else:
                new_source = _wrap_try_except(source, node, except_clause)
        else:
            new_source = _wrap_decorator(source, node, decorator)
    except ValueError as exc:
        return f"error: {exc}"

    # Validate the transformed source before anything is written.
    errors = parse_errors(parse_source(new_source, spec))
    if errors:
        first_line, message = errors[0]
        return (
            f"error: Transformed source has syntax errors near line "
            f"{first_line} ({message}). The file was NOT modified. "
            f"Check the transform parameters and retry."
        )
    # Tree-sitter's Python grammar is indentation-lenient, so also
    # validate with the stdlib parser for Python files; indentation
    # errors are only caught there.
    if target.suffix.lower() == ".py":
        try:
            ast.parse(new_source.decode("utf-8"))
        except SyntaxError as exc:
            return (
                f"error: Transformed source has a syntax error at line "
                f"{exc.lineno} ({exc.msg}). The file was NOT modified. "
                f"Check the transform parameters and retry."
            )

    new_node = _resolve(new_source, spec, node_type, qualified_name)[0]
    new_start, new_end = node_range(new_node)
    if transform == "try_except":
        if spec.extension == ".js":
            summary = (
                f"Wrapped '{qualified_name}' body in "
                f"try/catch({except_clause}): was lines {start}-{end}, now "
                f"{new_start}-{new_end}."
            )
        else:
            summary = (
                f"Wrapped '{qualified_name}' body in "
                f"try/except({except_clause}): was lines {start}-{end}, now "
                f"{new_start}-{new_end}."
            )
    else:
        summary = (
            f"Added decorator {decorator.strip()!r} to '{qualified_name}' "
            f"(was lines {start}-{end}, now {new_start}-{new_end})."
        )
    if dry_run:
        return f"[dry-run] {summary} The file was NOT modified."

    target.write_bytes(new_source)
    invalidate(target)
    return summary