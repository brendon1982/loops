"""The ``tool_metadata`` labelling factory.

``make_tool_metadata()`` builds the ``tool_metadata`` function one
registry offers for duplicate detection: a best-effort structured
metadata dict whose ``label`` names the actual target of the call.
"""

from __future__ import annotations

from tools.browser_tools import BROWSER_TOOLS, browser_label
from tools.core.board_dispatch import _board_label
from tools.core.board_dispatch import _feature_label
from tools.core.dispatch import _is_chat_registry
from tools.core.registry_names import BOARD_TOOLS
from tools.core.registry_names import FEATURE_TOOLS
from tools.core.registry_names import SUBAGENT_TOOLS


def make_tool_metadata(tools: list, *, board_tools: bool = False):
    """Build a ``tool_metadata`` labelling function for one tool set.

    ``tools`` is the registry's ``TOOLS`` list. A tool whose spec is not
    in ``tools`` falls through to the generic label branch, matching the
    "not visible in this registry" contract of ``make_execute_tool``.

    ``board_tools`` (chat registry only) makes the board tool names
    labelable even before their specs are appended to ``TOOLS``. The
    routing matches :func:`~tools.core.dispatch.make_execute_tool`:
    the spawn tool is labelable only where it is routable (a registry
    carrying a chat-marker name), so a read-only registry's labels
    never name the spawn tool.
    """
    registered = {spec["function"]["name"] for spec in tools}
    if board_tools:
        registered = (registered | BOARD_TOOLS | FEATURE_TOOLS
                      | (SUBAGENT_TOOLS if _is_chat_registry(tools)
                         else frozenset()))

    def tool_metadata(name: str, arguments: dict, *,
                      board_path: str | None = None) -> dict:
        """Best-effort structured metadata for duplicate detection.

        Always includes a human-readable `label` naming the actual target
        of the call (the command, or the tool plus path/range/mode/hunk
        count), so console output, logs, and stuck notes name what really
        ran.

        ``board_path`` (optional) is recorded in the metadata of board
        tool calls so logs name which board database was targeted.
        """
        metadata: dict = {"tool": name}
        if name == "run_command" and name in registered:
            command = str(arguments.get("command", "")).strip()
            metadata["command"] = command
            metadata["label"] = command
        elif name == "read_file" and name in registered:
            path = str(arguments.get("path", ""))
            metadata["path"] = path
            label = f"read_file {path}"
            start = arguments.get("start_line")
            end = arguments.get("end_line")
            if start is not None or end is not None:
                label += (f" lines {start if start is not None else 1}-"
                          f"{end if end is not None else 'end'}")
            metadata["label"] = label
        elif name == "read_image" and name in registered:
            path = str(arguments.get("path", ""))
            metadata["path"] = path
            metadata["label"] = f"read_image {path}"
        elif name == "search_file" and name in registered:
            pattern = str(arguments.get("pattern", ""))
            path = str(arguments.get("path") or "")
            metadata["pattern"] = pattern
            metadata["path"] = path
            label = f"search_file {pattern}"
            if path:
                label += f" in {path}"
            metadata["label"] = label
        elif name == "write_file" and name in registered:
            path = str(arguments.get("path", ""))
            mode = str(arguments.get("mode", "create"))
            metadata["path"] = path
            metadata["mode"] = mode
            metadata["label"] = f"write_file {path} (mode={mode})"
        elif name == "edit_file" and name in registered:
            path = str(arguments.get("path", ""))
            edits = arguments.get("edits") or []
            metadata["path"] = path
            metadata["hunks"] = len(edits)
            metadata["label"] = f"edit_file {path} ({len(edits)} hunk(s))"
        elif name == "code_outline" and name in registered:
            path = str(arguments.get("path", ""))
            metadata["path"] = path
            metadata["label"] = f"code_outline {path}"
        elif name == "code_symbol_at" and name in registered:
            path = str(arguments.get("path", ""))
            line = arguments.get("line")
            metadata["path"] = path
            metadata["line"] = line
            metadata["label"] = f"code_symbol_at {path}:{line}"
        elif name == "code_search_def" and name in registered:
            symbol = str(arguments.get("name", ""))
            path = str(arguments.get("path") or "")
            metadata["name"] = symbol
            metadata["path"] = path
            label = f"code_search_def {symbol}"
            if path:
                label += f" in {path}"
            metadata["label"] = label
        elif name == "code_search_node" and name in registered:
            kind = str(arguments.get("kind", ""))
            path = str(arguments.get("path") or "")
            metadata["kind"] = kind
            metadata["path"] = path
            label = f"code_search_node {kind}"
            if path:
                label += f" in {path}"
            metadata["label"] = label
        elif name == "code_edit_node" and name in registered:
            path = str(arguments.get("path", ""))
            qualified_name = str(arguments.get("qualified_name", ""))
            metadata["path"] = path
            metadata["qualified_name"] = qualified_name
            metadata["label"] = f"code_edit_node {path} {qualified_name}"
        elif name == "code_wrap_node" and name in registered:
            path = str(arguments.get("path", ""))
            qualified_name = str(arguments.get("qualified_name", ""))
            transform = str(arguments.get("transform", ""))
            metadata["path"] = path
            metadata["qualified_name"] = qualified_name
            metadata["transform"] = transform
            metadata["label"] = (
                f"code_wrap_node {path} {qualified_name} ({transform})")
        elif name == "progress_update" and name in registered:
            mode = str(arguments.get("mode") or "append")
            metadata["mode"] = mode
            metadata["label"] = f"progress_update (mode={mode})"
        elif name == "chat_rename" and name in registered:
            title = str(arguments.get("title") or "").strip()
            metadata["title"] = title
            metadata["label"] = (f'chat_rename "{title}"') if title \
                else "chat_rename"
        elif name == "set_workspace_scope" and name in registered:
            path = str(arguments.get("path") or "").strip()
            metadata["path"] = path
            metadata["label"] = (f'set_workspace_scope "{path}"') if path \
                else "set_workspace_scope (reset)"
        elif name == "read_skill" and name in registered:
            skill = str(arguments.get("name") or "").strip()
            metadata["name"] = skill
            metadata["label"] = (f'read_skill "{skill}"') if skill \
                else "read_skill"
        elif name == "subagent" and name in registered:
            label = str(arguments.get("label") or "").strip()
            metadata["label"] = (
                f'subagent "{label}"' if label else "subagent spawn")
        elif name == "subagent_report" and name in registered:
            status = str(arguments.get("status") or "").strip()
            metadata["status"] = status or None
            metadata["label"] = (
                f'subagent_report (status={status})' if status
                else "subagent_report")
        elif name == "subagent_transcript" and name in registered:
            run_id = str(arguments.get("run_id") or "").strip()
            metadata["run_id"] = run_id
            metadata["label"] = (
                f'subagent_transcript {run_id}' if run_id
                else "subagent_transcript")
        elif name == "compact" and name in registered:
            metadata["label"] = "compact"
        elif name in BROWSER_TOOLS and name in registered:
            metadata["label"] = browser_label(name, arguments)
        elif name in FEATURE_TOOLS and name in registered:
            metadata["board_path"] = board_path
            metadata["label"] = _feature_label(name, arguments)
        elif name in BOARD_TOOLS and name in registered:
            metadata["board_path"] = board_path
            metadata["label"] = _board_label(name, arguments)
        else:
            metadata["label"] = name
        return metadata

    return tool_metadata
