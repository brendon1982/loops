"""Loop tool registry: the tool set offered to the Ralph loops.

``ralph/`` (api.py, iteration.py) and ``ralphman/loop/engine.py`` import
``TOOLS``, ``execute_tool``, and ``tool_metadata`` from here. The
dispatch logic and tool implementations are shared with the chat
registry via ``tools/core.py``; this module only decides which tools the
loops see.

The loop registry starts with the four core tools (run_command,
read_file, write_file, edit_file). The upcoming board tools
(``board_list``, ``board_read``, ``board_create``, ``board_update``,
``board_delete``, ``board_move``, ``board_history``, ``board_events``,
``board_query``, ``board_stats``, ``board_search``, ``board_tag``,
``board_link``, ``board_comment``, ``board_watch``) are chat-only and
must NOT be registered here.
"""

from __future__ import annotations

from tools.core import CORE_TOOL_SPECS, ToolOutcome, make_execute_tool, make_tool_metadata

#: The tools the Ralph loops offer to the model.
TOOLS = list(CORE_TOOL_SPECS)

execute_tool = make_execute_tool(TOOLS)
tool_metadata = make_tool_metadata(TOOLS)

__all__ = ["TOOLS", "ToolOutcome", "execute_tool", "tool_metadata"]
