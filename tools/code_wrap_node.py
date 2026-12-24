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
* Handle resolution mirrors ``code_edit_node``: fresh read,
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
from tools.code.descriptions import (
    decorator_support_text,
    except_clause_text,
    try_except_idiom_text,
)
from tools.code.ts_adapter import MissingLanguagePackageError
from tools.code.ts_languages import (
    UnsupportedLanguageError,
    unsupported_language_message,
)
from tools.code_edit_node import _NODE_TYPES, _resolve, splice_range

TOOL_NAME = "code_wrap_node"

TOOL_SPEC = {
    "type": "function",
    "short_description": "wrap a function body in "
                         "the language's error-handling idiom or add a "
                         "decorator",
    "nudge_section": "code",
    "function": {
        "name": TOOL_NAME,
        "description": (
            "Apply a structural transform to a function or method "
            "identified by its handle, not by exact text matching. "
            "'qualified_name' is the '::'-joined chain, e.g. "
            "'SchedulerService::run'. 'transform' is 'try_except' "
            f"(wrap the body in the language's error-handling idiom: "
            f"{try_except_idiom_text()}) or 'decorator' (add a "
            f"decorator line above the definition; "
            f"{decorator_support_text()}; required 'decorator', e.g. "
            f"'@staticmethod'). The 'except_clause' parameter: "
            f"{except_clause_text().lower()} The handler body is the "
            f"language's re-raise idiom. The result is validated by "
            f"parsing; a broken file is never written. Set 'dry_run' "
            f"to preview without writing."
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
                        "For 'try_except': the language-specific "
                        "parameter (exception type, catch parameter "
                        "name, or recovered value's name -- see the "
                        "tool description for per-language defaults)."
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
    registry=None,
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

    if transform == "try_except":
        try:
            if except_clause is None:
                except_clause = spec.default_except_clause()
            except_clause = except_clause.strip()
            if not except_clause:
                return (
                    f"error: {spec.empty_except_clause_message()}"
                )
        except NotImplementedError as exc:
            # The transform is not applicable to this language (e.g.
            # Rust has no try/catch); the plugin supplies the
            # actionable message instead of crashing on the raw
            # exception.
            return f"error: {exc}"
    else:  # decorator
        if not spec.supports_decorator():
            return f"error: {spec.decorator_not_supported_message()}"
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
    except MissingLanguagePackageError as exc:
        return f"error: {exc}"
    except HandleResolutionError as exc:
        return f"error: {exc}"

    start, end = node_range(node)
    try:
        if transform == "try_except":
            new_source = spec.wrap_try_except(source, node, except_clause)
        else:
            new_source = spec.wrap_decorator(source, node, decorator)
    except ValueError as exc:
        return f"error: {exc}"
    except NotImplementedError as exc:
        # The transform is not applicable to this language (e.g. Rust
        # has no try/catch); the plugin supplies the actionable
        # message instead of the caller crashing on the raw exception.
        return f"error: {exc}"

    # Validate the transformed source before anything is written.
    errors = spec.validate_transform(new_source)
    if errors:
        first_line, message = errors[0]
        return (
            f"error: Transformed source has syntax errors near line "
            f"{first_line} ({message}). The file was NOT modified. "
            f"Check the transform parameters and retry."
        )

    new_node = _resolve(new_source, spec, node_type, qualified_name)[0]
    new_start, new_end = node_range(new_node)
    if transform == "try_except":
        summary = (
            f"Wrapped '{qualified_name}' body in "
            f"{spec.try_except_label()}({except_clause}): was lines "
            f"{start}-{end}, now {new_start}-{new_end}."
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
