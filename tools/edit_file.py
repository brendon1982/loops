"""The `edit_file` tool: apply exact-match find/replace hunks to a file.

Replaces embedded `str.replace` scripts and one-rule-per-call appends.
Multiple hunks are applied in order; each `find` must match exactly once,
which gives a clear failure signal instead of silent mis-edits.
"""

from __future__ import annotations

from pathlib import Path

TOOL_NAME = "edit_file"

#: Default cap on the number of hunks in one call. The loop used to allow
#: unbounded hunk counts; 50 is far above any legitimate edit batch and
#: protects against very large payloads. Configurable via ``maxEditHunks`` /
#: ``--max-edit-hunks`` (see ``ralphman/loop/settings.py``).
DEFAULT_MAX_HUNKS = 50

TOOL_SPEC = {
    "type": "function",
    "short_description": "apply exact-match find/replace hunks "
                         "to a file",
    "nudge_section": "file",
    "function": {
        "name": TOOL_NAME,
        "description": (
            "Edit a text file in the workspace by applying a list of "
            "{find, replace} hunks in order. Each find must match exactly "
            "once; if any hunk fails, no changes are written."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "File path relative to the workspace.",
                },
                "edits": {
                    "type": "array",
                    "description": "Hunks to apply, in order.",
                    "items": {
                        "type": "object",
                        "properties": {
                            "find": {"type": "string"},
                            "replace": {"type": "string"},
                        },
                        "required": ["find", "replace"],
                        "additionalProperties": False,
                    },
                    "minItems": 1,
                },
            },
            "required": ["path", "edits"],
            "additionalProperties": False,
        },
    },
}


def edit_file(
    path: str,
    edits: list[dict],
    workspace: Path,
    max_hunks: int = DEFAULT_MAX_HUNKS,
) -> str:
    """Apply exact-match hunks to `path`; return a model-visible result string.

    ``max_hunks`` caps the number of hunks in one call; the loop flows the
    configured ``maxEditHunks`` setting in through
    ``tools.core.make_execute_tool``.
    """
    if not path or not path.strip():
        return "error: path must not be empty"
    if not isinstance(edits, list) or not edits:
        return "error: edits must be a non-empty list of {find, replace} objects"
    if max_hunks < 1:
        return "error: max_hunks must be at least 1"
    if len(edits) > max_hunks:
        return (
            f"error: {len(edits)} hunks exceeds max_hunks ({max_hunks}); "
            f"split the edit into smaller calls"
        )

    target = (workspace / path).resolve()
    try:
        target.relative_to(workspace.resolve())
    except ValueError:
        return f"error: path escapes the workspace: {path}"
    if not target.is_file():
        return f"error: no such file: {path}"

    try:
        text = target.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return f"error: could not read {path}: {exc}"

    for index, edit in enumerate(edits):
        if not isinstance(edit, dict):
            return f"error: edit {index} is not an object"
        find = edit.get("find")
        replace = edit.get("replace")
        if not isinstance(find, str) or not isinstance(replace, str):
            return (
                f"error: edit {index} must have string 'find' and 'replace' fields"
            )
        count = text.count(find)
        if count == 0:
            return (
                f"error: edit {index} find text not found in {path}:\n"
                f"{find!r}"
            )
        if count > 1:
            return (
                f"error: edit {index} find text matches {count} times in "
                f"{path} (must be unique):\n{find!r}"
            )
        text = text.replace(find, replace, 1)

    try:
        target.write_text(text, encoding="utf-8")
    except OSError as exc:
        return f"error: could not write {path}: {exc}"

    return f"ok: applied {len(edits)} edit(s) to {path}"
