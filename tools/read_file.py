"""The `read_file` tool: read a file with optional line range and byte cap.

Replaces `cat`/`head`/`tail` and the "re-open and print one more slice"
pattern. Output is bounded by construction: the tool truncates and reports
the truncation so the model knows to page.
"""

from __future__ import annotations

from pathlib import Path

TOOL_NAME = "read_file"

TOOL_SPEC = {
    "type": "function",
    "short_description": "read a file, optionally by line range, "
                         "with a byte cap",
    "nudge_section": "file",
    "function": {
        "name": TOOL_NAME,
        "description": (
            "Read a text file in the workspace. Optionally restrict to a line "
            "range (1-based, inclusive) and cap the returned bytes. Output is "
            "truncated with an explicit marker when it exceeds the cap."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "File path relative to the workspace.",
                },
                "start_line": {
                    "type": "integer",
                    "description": "First line to return (1-based, inclusive).",
                },
                "end_line": {
                    "type": "integer",
                    "description": "Last line to return (1-based, inclusive).",
                },
                "max_bytes": {
                    "type": "integer",
                    "description": "Maximum bytes of content to return.",
                },
            },
            "required": ["path"],
            "additionalProperties": False,
        },
    },
}

DEFAULT_MAX_BYTES = 8000


def read_file(
    path: str,
    workspace: Path,
    start_line: int | None = None,
    end_line: int | None = None,
    max_bytes: int | None = None,
    default_max_bytes: int = DEFAULT_MAX_BYTES,
) -> str:
    """Read `path` under `workspace` and return a model-visible result string.

    `max_bytes` caps the returned content. When the caller does not supply
    one, `default_max_bytes` (flowed through from the CLI's `--max-output`)
    is used instead of the module-level default.
    """
    if not path or not path.strip():
        return "error: path must not be empty"
    if max_bytes is None:
        max_bytes = default_max_bytes
    if max_bytes < 1:
        return "error: max_bytes must be at least 1"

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

    lines = text.splitlines()
    total_lines = len(lines)

    start = 1 if start_line is None else int(start_line)
    end = total_lines if end_line is None else int(end_line)
    if start < 1:
        start = 1
    if end > total_lines:
        end = total_lines
    if start > total_lines:
        start = total_lines + 1
    if end < start:
        end = start - 1

    selected = lines[start - 1 : end]
    body = "\n".join(selected)
    if selected:
        body += "\n"

    truncated = False
    if len(body.encode("utf-8")) > max_bytes:
        body = body.encode("utf-8")[:max_bytes].decode("utf-8", errors="ignore")
        truncated = True

    header = [
        f"path: {path}",
        f"lines: {start}-{end} of {total_lines}",
    ]
    if truncated:
        header.append(f"truncated: true (max_bytes={max_bytes})")
    header.append("content:")
    return "\n".join(header) + "\n" + (body if body else "(empty)")
