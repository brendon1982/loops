"""The `code_search_def` tool: where is a symbol defined?

Searches the workspace's source files (the registered languages) for
definition nodes (classes, functions, methods) whose name matches
exactly, and returns one compact line per match:

    SchedulerService::run  ralphman/scheduler.py:23-40

Design notes:

* Matching is by node type and exact name -- never substring. A
  variable like ``scheduler_service_config`` never matches the class
  ``SchedulerService``.
* ``path`` is optional: restrict the search to one file or directory,
  or omit it to search the whole workspace.
* The walk skips ``__pycache__``, ``.venv``, ``venv``, ``node_modules``,
  ``.git``, ``vendor``, ``vendored``, and ``third_party`` (the same
  exclusion list as ``tests/guardrails/test_file_size_guardrail.py``).
* Files with syntax errors are skipped silently but counted; a note
  reports how many were skipped.
* Results are sorted by path then line, capped at ``max_results``
  (``codeSearchDefMaxResults``, default 20) and bounded by ``max_bytes``
  (``codeSearchDefMaxBytes``, default 102400), each with a truncation
  marker reporting the true total.

This tool is NOT registered in any registry yet; registration is a
separate later goal.
"""

from __future__ import annotations

from pathlib import Path

from tools.code import get_tree, node_range, parse_errors
from tools.code.defs import definition_name, iter_definitions, qualified_name
from tools.code.descriptions import supported_languages_text
from tools.code.languages import supported_extensions
from tools.code.ts_adapter import MissingLanguagePackageError
from tools.code.ts_languages import spec_for_path

TOOL_NAME = "code_search_def"

TOOL_SPEC = {
    "type": "function",
    "short_description": "find where a symbol is "
                         "defined by exact name (workspace-wide)",
    "nudge_section": "code",
    "function": {
        "name": TOOL_NAME,
        "description": (
            f"Find where a symbol is defined: search source files "
            f"({supported_languages_text()}) for classes, functions, "
            f"and methods whose name matches exactly (no fuzzy or "
            f"substring matching). Returns one line per match: "
            f"'qualified_name  path:start-end' (1-based inclusive "
            f"lines), sorted by path then line. Optionally restrict the "
            f"search to one file or directory via 'path'; omit it to "
            f"search the whole workspace."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": "Exact name of the definition to find.",
                },
                "path": {
                    "type": "string",
                    "description": (
                        "Optional file or directory path relative to the "
                        "workspace to restrict the search. Omit to search "
                        "the whole workspace."
                    ),
                },
            },
            "required": ["name"],
            "additionalProperties": False,
        },
    },
}

#: Default cap on matches returned (``codeSearchDefMaxResults``).
DEFAULT_MAX_RESULTS = 20

#: Default byte budget for the output (``codeSearchDefMaxBytes``).
DEFAULT_MAX_BYTES = 102_400

#: Directories that are never walked (same list as the file-size
#: guardrail test).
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


def _search_file(path: Path, name: str, definition_types, spec=None):
    """Return ``(matches, skipped)`` for one file.

    ``matches`` is a list of ``(qualified_name, start, end)`` tuples;
    ``skipped`` is True when the file has syntax errors (it is then
    skipped silently but counted by the caller). ``spec`` (the
    ``LanguagePlugin`` for the file) is passed to the tree cache so
    workspace-scoped parsing is used.
    """
    try:
        tree = get_tree(path, spec)
    except (MissingLanguagePackageError, OSError, UnicodeDecodeError):
        return [], True
    if parse_errors(tree):
        return [], True
    matches = []
    for node in iter_definitions(tree.root_node, definition_types):
        if definition_name(node) != name:
            continue
        start, end = node_range(node)
        matches.append((qualified_name(node, definition_types), start, end))
    return matches, False


def code_search_def(
    name: str,
    workspace: Path,
    path: str | None = None,
    max_results: int | None = None,
    max_bytes: int | None = None,
    default_max_results: int = DEFAULT_MAX_RESULTS,
    default_max_bytes: int = DEFAULT_MAX_BYTES,
    registry=None,
) -> str:
    """Search for definitions named ``name`` and return a result string.

    ``path`` optionally restricts the search to one file or directory
    under ``workspace``. ``max_results`` caps the number of matches
    returned and ``max_bytes`` bounds the output size; when the caller
    does not supply one, the corresponding ``default_*`` value (flowed
    through from settings) is used instead of the module-level default.
    """
    if not name or not name.strip():
        return (
            "error: name must not be empty. Pass the exact symbol name, "
            "e.g. code_search_def(name='SchedulerService')."
        )
    name = name.strip()
    if max_results is None:
        max_results = default_max_results
    if max_bytes is None:
        max_bytes = default_max_bytes
    if max_results < 1:
        return "error: max_results must be at least 1"
    if max_bytes < 1:
        return "error: max_bytes must be at least 1"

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
            matches, was_skipped = _search_file(file_path, name,
                                                spec.definition_types,
                                                spec)
            if was_skipped:
                skipped += 1
                continue
            rel = file_path.relative_to(workspace).as_posix()
            for qual, start, end in matches:
                results.append((rel, start, end, qual))
    results.sort(key=lambda item: (item[0], item[1]))

    lines = []
    total = len(results)
    shown = results[:max_results]
    for rel, start, end, qual in shown:
        lines.append(f"{qual}  {rel}:{start}-{end}")
    if total > len(shown):
        lines.append(
            f"... {total - len(shown)} more matches not shown "
            f"(cap: {max_results} results)."
        )
    if skipped:
        lines.append(f"Skipped {skipped} file(s) with syntax errors.")

    # Enforce the byte budget by dropping trailing lines (the truncation
    # and skip notes stay so the true totals are always reported).
    notes = lines[len(shown):]
    body = lines[:len(shown)]
    while body and len("\n".join(body + notes).encode("utf-8")) > max_bytes:
        body.pop()
    if body and len(body) < len(shown):
        dropped = len(shown) - len(body)
        notes.insert(
            0,
            f"... {dropped} more matches not shown (byte budget: "
            f"{max_bytes} bytes).",
        )
    lines = body + notes

    if not lines:
        return (
            f"No definition named '{name}' found. Check spelling, or use "
            f"code_search_node to search by structure."
        )
    return "\n".join(lines)
