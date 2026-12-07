"""The `write_file` tool: create or append to a file in one call.

Replaces heredoc writes and chunked appends. The harness verifies the write
(byte count) in the same round trip.
"""

from __future__ import annotations

from pathlib import Path

TOOL_NAME = "write_file"

TOOL_SPEC = {
    "type": "function",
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
) -> str:
    """Write `content` to `path` under `workspace`; return a result string."""
    if not path or not path.strip():
        return "error: path must not be empty"
    if mode not in ("create", "append"):
        return f"error: mode must be 'create' or 'append', got {mode!r}"

    target = (workspace / path).resolve()
    try:
        target.relative_to(workspace.resolve())
    except ValueError:
        return f"error: path escapes the workspace: {path}"

    data = content.encode("utf-8")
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
