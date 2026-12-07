"""Tool registry: dispatch model tool calls to the tool modules.

Each tool lives in its own module under `tools/`. `ralph.py` imports
`TOOLS`, `execute_tool`, and `tool_metadata` from here.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from tools.edit_file import TOOL_SPEC as EDIT_FILE_SPEC
from tools.edit_file import edit_file
from tools.read_file import TOOL_SPEC as READ_FILE_SPEC
from tools.read_file import read_file
from tools.run_command import TOOL_SPEC as RUN_COMMAND_SPEC
from tools.run_command import run_command
from tools.write_file import TOOL_SPEC as WRITE_FILE_SPEC
from tools.write_file import write_file

TOOLS = [RUN_COMMAND_SPEC, READ_FILE_SPEC, WRITE_FILE_SPEC, EDIT_FILE_SPEC]


@dataclass
class ToolOutcome:
    """Result of executing one tool call."""

    result: str
    exit_code: int | None
    duration_s: float
    timed_out: bool
    command: str
    metadata: dict


def _resolve_workspace_path(workspace: Path, path: str) -> Path | None:
    target = (workspace / path).resolve()
    try:
        target.relative_to(workspace.resolve())
    except ValueError:
        return None
    return target


def execute_tool(
    name: str,
    arguments: dict,
    *,
    workspace: Path,
    shell: list[str],
    shell_kind: str,
    timeout: float,
    max_output: int,
) -> ToolOutcome:
    """Execute one tool call and return a ToolOutcome."""
    if name == "run_command":
        command = str(arguments.get("command", ""))
        result, exit_code, elapsed, timed_out = run_command(
            command, workspace, shell, shell_kind, timeout, max_output
        )
        return ToolOutcome(
            result=result,
            exit_code=exit_code,
            duration_s=elapsed,
            timed_out=timed_out,
            command=command,
            metadata={"tool": name, "command": command},
        )

    if name == "read_file":
        path = str(arguments.get("path", ""))
        result = read_file(
            path,
            workspace,
            start_line=arguments.get("start_line"),
            end_line=arguments.get("end_line"),
            max_bytes=arguments.get("max_bytes"),
            default_max_bytes=max_output,
        )
        return ToolOutcome(
            result=result,
            exit_code=None,
            duration_s=0.0,
            timed_out=False,
            command=f"read_file {path}",
            metadata={"tool": name, "path": path},
        )

    if name == "write_file":
        path = str(arguments.get("path", ""))
        content = str(arguments.get("content", ""))
        mode = str(arguments.get("mode", "create"))
        result = write_file(path, content, workspace, mode=mode)
        return ToolOutcome(
            result=result,
            exit_code=None,
            duration_s=0.0,
            timed_out=False,
            command=f"write_file {path} (mode={mode})",
            metadata={"tool": name, "path": path, "mode": mode},
        )

    if name == "edit_file":
        path = str(arguments.get("path", ""))
        edits = arguments.get("edits") or []
        result = edit_file(path, edits, workspace)
        return ToolOutcome(
            result=result,
            exit_code=None,
            duration_s=0.0,
            timed_out=False,
            command=f"edit_file {path} ({len(edits)} hunk(s))",
            metadata={"tool": name, "path": path, "hunks": len(edits)},
        )

    return ToolOutcome(
        result=f"error: unknown tool {name!r}",
        exit_code=None,
        duration_s=0.0,
        timed_out=False,
        command="",
        metadata={"tool": name},
    )


def tool_metadata(name: str, arguments: dict) -> dict:
    """Best-effort structured metadata for duplicate detection."""
    metadata: dict = {"tool": name}
    if name == "run_command":
        metadata["command"] = str(arguments.get("command", "")).strip()
    elif name in ("read_file", "write_file", "edit_file"):
        metadata["path"] = str(arguments.get("path", ""))
    return metadata
