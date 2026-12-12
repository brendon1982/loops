"""The v2 loop tool registry: the tool set offered to ``ralphman.loop``.

``ralphman/loop/engine.py`` and ``ralphman/loop/api.py`` import ``TOOLS``,
``execute_tool``, and ``tool_metadata`` from here. The v1 loop
(``ralph/``) keeps importing the unchanged ``tools/loop_registry.py``:
this module exists so the v2 loop can offer tools (``progress_update``,
goal C) that v1 must never see.

The v2 tool set is the four core tools (run_command, read_file,
write_file, edit_file) plus ``progress_update``. The dispatch logic and
tool implementations stay shared with the other registries via
``tools/core.py``; this module only decides which tools the v2 loop
sees.
"""

from __future__ import annotations

from tools.core import (
    CODE_TOOL_SPECS,
    CORE_TOOL_SPECS,
    PROGRESS_UPDATE_TOOL_SPEC,
    ToolOutcome,
    make_execute_tool,
    make_tool_metadata,
)

#: The tools the v2 loop offers to the model: the core tools, the
#: Tree-sitter code tools (goal 41), and ``progress_update``.
TOOLS = list(CORE_TOOL_SPECS) + list(CODE_TOOL_SPECS) + [
    PROGRESS_UPDATE_TOOL_SPEC]

execute_tool = make_execute_tool(TOOLS)
tool_metadata = make_tool_metadata(TOOLS)

__all__ = ["TOOLS", "ToolOutcome", "execute_tool", "tool_metadata"]
