"""The review tool registry: the tool set offered to review agents.

``ralphman/agent/runner.py`` (the bounded single-shot agent runner,
goal 13) binds this registry into its runs: the review steps inspect
and verify the change with the four core tools (run_command, read_file,
write_file, edit_file) and nothing else — no board tools, no
``progress_update``. The ``propose_goal`` tool for consolidation lands
with the coordinator (goal 14) and is deliberately NOT here: this
registry stays pure.

The dispatch logic and tool implementations stay shared with the other
registries via ``tools/core.py``; this module only decides which tools
the review agent sees.
"""

from __future__ import annotations

from tools.core import (
    CORE_TOOL_SPECS,
    ToolOutcome,
    make_execute_tool,
    make_tool_metadata,
)

#: The tools the review agent offers to the model: the four core tools.
TOOLS = list(CORE_TOOL_SPECS)

execute_tool = make_execute_tool(TOOLS)
tool_metadata = make_tool_metadata(TOOLS)

__all__ = ["TOOLS", "ToolOutcome", "execute_tool", "tool_metadata"]
