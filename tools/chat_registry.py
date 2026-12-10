"""Chat tool registry: the tool set offered to the RalphMan chat.

``ralphman/chat_engine.py`` imports ``TOOLS``, ``execute_tool``, and
``tool_metadata`` from here. The dispatch logic and tool implementations
are shared with the loop registry via ``tools/core.py``; this module only
decides which tools the chat sees.

The chat registry starts with the four core tools (run_command,
read_file, write_file, edit_file). The upcoming board tools
(``board_list``, ``board_read``, ``board_create``, ``board_update``,
``board_delete``, ``board_move``, ``board_history``, ``board_events``,
``board_query``, ``board_stats``, ``board_search``, ``board_tag``,
``board_link``, ``board_comment``, ``board_watch``) are registered here
ONLY — the loop registry (``tools/loop_registry.py``) must not include
them.
"""

from __future__ import annotations

from tools.board_comment import BOARD_COMMENT_TOOL_SPECS
from tools.board_insight import BOARD_INSIGHT_TOOL_SPECS
from tools.board_link import BOARD_LINK_TOOL_SPECS
from tools.board_query import BOARD_QUERY_TOOL_SPECS
from tools.board_search import BOARD_SEARCH_TOOL_SPECS
from tools.board_tag import BOARD_TAG_TOOL_SPECS
from tools.board_tools import BOARD_CORE_TOOL_SPECS
from tools.board_watch import BOARD_WATCH_TOOL_SPECS
from tools.core import CORE_TOOL_SPECS, ToolOutcome, make_execute_tool, make_tool_metadata
from tools.feature_tools import FEATURE_TOOL_SPECS

#: The tools the chat offers to the model. Append new chat-only tool
#: specs here (board tools included) when they land.
TOOLS = (list(CORE_TOOL_SPECS) + list(BOARD_CORE_TOOL_SPECS)
         + list(BOARD_INSIGHT_TOOL_SPECS) + list(BOARD_QUERY_TOOL_SPECS)
         + list(BOARD_SEARCH_TOOL_SPECS) + list(BOARD_TAG_TOOL_SPECS)
         + list(BOARD_LINK_TOOL_SPECS) + list(BOARD_COMMENT_TOOL_SPECS)
         + list(BOARD_WATCH_TOOL_SPECS) + list(FEATURE_TOOL_SPECS))

execute_tool = make_execute_tool(TOOLS, board_tools=True)
tool_metadata = make_tool_metadata(TOOLS, board_tools=True)

__all__ = ["TOOLS", "ToolOutcome", "execute_tool", "tool_metadata"]
