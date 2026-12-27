"""The `write_file` tool: create or append to a file in one call.

Replaces heredoc writes and chunked appends. The harness verifies the write
(byte count) in the same round trip.
"""

from __future__ import annotations

from pathlib import Path

TOOL_NAME = "write_file"

#: Default cap on the content of a single write. The loop used to allow
#: unbounded writes; this default (1 MB) protects against the model
#: attempting multi-megabyte writes in one call while staying far above
#: any legitimate single write. Configurable via ``maxWriteSize`` /
#: ``--max-write-size`` (see ``ralphman/loop/settings.py``).
DEFAULT_MAX_WRITE_SIZE = 1_000_000

TOOL_SPEC = {
    "type": "function",
    "short_description": "create or append to a file in one call",
    "nudge_section": "file",
    "function": {
        "name": TOOL_NAME,
        "description": (
            "Write content to a file in the workspace. mode 'create' replaces "
            "the file (creating parent directories); mode 'append' adds to the "
            "end. Returns the resulting byte count."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "File path relative to the workspace.",
                },
                "content": {
                    "type": "string",
                    "description": "Text content to write.",
                },
                "mode": {
                    "type": "string",
                    "enum": ["create", "append"],
                    "description": "'create' (default) or 'append'.",
                },
            },
            "required": ["path", "content"],
            "additionalProperties": False,
        },
    },
}


def write_file(
    path: str,
    content: str,
    workspace: Path,
    mode: str = "create",
    max_write_size: int = DEFAULT_MAX_WRITE_SIZE,
) -> str:
    """Write `content` to `path` under `workspace`; return a result string.

    ``max_write_size`` caps the content of a single call in bytes; the
    loop flows the configured ``maxWriteSize`` setting in through
    ``tools.core.make_execute_tool``.
    """
    if not path or not path.strip():
        return "error: path must not be empty"
    if mode not in ("create", "append"):
        return f"error: mode must be 'create' or 'append', got {mode!r}"
    if max_write_size < 1:
        return "error: max_write_size must be at least 1"

    data = content.encode("utf-8")
    if len(data) > max_write_size:
        return (
            f"error: content is {len(data)} bytes, which exceeds "
            f"max_write_size ({max_write_size} bytes); split the write "
            f"into smaller calls"
        )

    target = (workspace / path).resolve()
    try:
        target.relative_to(workspace.resolve())
    except ValueError:
        return f"error: path escapes the workspace: {path}"

    try:
        if mode == "append":
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("ab") as handle:
                handle.write(data)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
    except OSError as exc:
        return f"error: could not write {path}: {exc}"

    return (
        f"ok: wrote {len(data)} bytes to {path} (mode={mode})\n"
        f"total_size: {target.stat().st_size} bytes"
    )
