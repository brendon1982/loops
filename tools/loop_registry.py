"""Loop tool registry: the tool set offered to the Ralph loops.

``ralph/`` (api.py, iteration.py) and ``ralphman/loop/engine.py`` import
``TOOLS``, ``execute_tool``, and ``tool_metadata`` from here. The
dispatch logic and tool implementations are shared with the chat
registry via ``tools/core.py``; this module only decides which tools the
loops see.

The loop registry starts with the four core tools (run_command,
read_file, write_file, edit_file). The board tools (``goal_list``,
``goal_read``, ``goal_create``, ``goal_update``, ``goal_delete``,
``goal_move``, ``board_history``, ``goal_events``, ``board_query``,
``board_stats``, ``board_search``, ``goal_tag``, ``goal_link``,
``goal_comment``, ``goal_watch``, ``feature_watch``) are chat-only
and must NOT be registered here.
"""

from __future__ import annotations

from tools.core import (
    CODE_TOOL_SPECS,
    CORE_TOOL_SPECS,
    ToolOutcome,
    make_execute_tool,
    make_tool_metadata,
)

#: The tools the Ralph loops offer to the model: the core tools plus
#: the Tree-sitter code tools (goal 41).
TOOLS = list(CORE_TOOL_SPECS) + list(CODE_TOOL_SPECS)

execute_tool = make_execute_tool(TOOLS)
tool_metadata = make_tool_metadata(TOOLS)

__all__ = ["TOOLS", "ToolOutcome", "execute_tool", "tool_metadata"]
