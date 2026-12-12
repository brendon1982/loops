"""The consolidation tool registry: review tools plus ``propose_goal``.

The consolidation agent is the last stage of a review
pipeline run: it reads the round's findings and decides which follow-up
goals the feature needs. It gets the review registry's tool set (the
read-only tools plus ``progress_update`` — no board tools, no
``write_file``/``edit_file``) plus exactly one extra tool,
``propose_goal`` (``tools/propose_goal.py``), which
records proposals into board.db. The agent never sees the board.
``progress_update`` inherits from the review registry: the
consolidation agent reads the reviewers' findings from the per-feature
progress record (the coordinator wires the same ``ProgressStore``) and
may condense it before proposing.

The review registry (``tools/review_registry.py``) stays pure: this
module is a *variant* of it, built from the same shared core factories
in ``tools/core.py``.
"""

from __future__ import annotations

from tools.core import (
    CORE_TOOL_SPECS,
    ToolOutcome,
    make_execute_tool,
    make_tool_metadata,
)
from tools.propose_goal import TOOL_SPEC as PROPOSE_GOAL_SPEC
from tools.review_registry import TOOLS as REVIEW_TOOLS

#: The tools the consolidation agent offers to the model: the review
#: registry's read-only tools plus ``propose_goal``.
TOOLS = list(REVIEW_TOOLS) + [PROPOSE_GOAL_SPEC]

execute_tool = make_execute_tool(TOOLS)
tool_metadata = make_tool_metadata(TOOLS)

__all__ = ["TOOLS", "ToolOutcome", "execute_tool", "tool_metadata"]