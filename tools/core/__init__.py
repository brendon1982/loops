"""Shared tool core: outcome type, dispatch, and metadata labelling.

This module is the shared core behind the two registries:

- ``tools/chat_support/chat_registry.py`` — the tool set offered to the chat engine
  (``ralphman/chat_engine.py``).
- ``tools/loop_registry.py`` — the tool set offered to the Ralph loops
  (``ralph/`` and ``ralphman/loop/engine.py``).

Both registries build their public API (``TOOLS``, ``execute_tool``,
``tool_metadata``) from the factories in this module, so the tool
implementations and dispatch logic stay shared while each registry can
offer a different tool set.

Registration points
-------------------

Every tool — including the board tools (`goal_list`, `goal_read`,
`goal_create`, `goal_update`, `goal_delete`, `goal_move`,
`board_history`, `goal_events`, `board_query`, `board_stats`,
`board_search`, `goal_tag`, `goal_link`, `goal_comment`,
`goal_watch`) — must hit three registration points:

1. **The registry's ``TOOLS`` list** — append the tool's ``TOOL_SPEC``
   (name, description, JSON-schema parameters) so the model sees it and
   the spec tests pass. Board tools are registered in the chat registry
   only.
2. **``make_execute_tool()`` dispatch** — add an ``if name == "<tool>":``
   branch that calls the tool function and returns a ``ToolOutcome``.
   Board tools receive the resolved ``board_path`` keyword argument (see
   below).
3. **``make_tool_metadata()`` labelling** — add an ``elif`` branch
   producing a human-readable ``label`` naming the actual target of the
   call, so console output and logs name what really ran.

Board path plumbing
-------------------

``execute_tool()`` accepts an optional ``board_path`` keyword argument:
the board database the board tools operate on. Callers (the v2 loop
engine, ``ralph/iteration.py``) pass the configured value from
``ralphman/loop/settings.py``; when it is ``None`` the board tools resolve
their own default (``<workspace>/ralphman/data/board.db``, see
``tools/feature_board/board_support.py``). Tool functions must never hard-code a data
directory.

The implementation lives in focused sibling modules:

- ``tools/core/outcome.py`` — the ``ToolOutcome`` result type.
- ``tools/core/registry_names.py`` — the spec aliases and tool-name
  sets (``CORE_TOOL_SPECS``, ``BOARD_TOOLS``, ``FEATURE_TOOLS``, ...).
- ``tools/core/board_dispatch.py`` — the board/feature dispatch tables
  and label helpers.
- ``tools/core/tool_policy.py`` — the composable tool-policy chain over
  ``ToolOutcome`` results (the result ceiling member; see
  ``docs/tool-policy.md``).
- ``tools/core/dispatch.py`` — ``make_execute_tool()``.
- ``tools/core/metadata.py`` — ``make_tool_metadata()``.

This package re-exports the public names so ``from tools.core import
...`` keeps working unchanged.
"""

from __future__ import annotations

from tools.core.api_spec import api_spec
from tools.core.api_spec import api_specs
from tools.core.board_dispatch import _BOARD_CORE_DISPATCH
from tools.core.board_dispatch import _FEATURE_DISPATCH
from tools.core.board_dispatch import _board_dispatch_with_limits
from tools.core.board_dispatch import _board_label
from tools.core.board_dispatch import _feature_label
from tools.core.dispatch import make_execute_tool
from tools.core.metadata import make_tool_metadata
from tools.core.outcome import ToolOutcome
from tools.core.registry_names import BOARD_TOOLS
from tools.core.registry_names import SUBAGENT_TOOLS
from tools.core.registry_names import CHAT_RENAME_TOOL_SPEC
from tools.core.registry_names import CODE_TOOL_SPECS
from tools.core.registry_names import CODE_TOOLS
from tools.core.registry_names import CORE_TOOL_SPECS
from tools.core.registry_names import FEATURE_CARD_TOOLS
from tools.core.registry_names import FEATURE_TOOLS
from tools.core.registry_names import GOAL_CARD_TOOLS
from tools.core.registry_names import PROGRESS_UPDATE_TOOL_SPEC
from tools.core.registry_names import READ_IMAGE_TOOL_SPEC
from tools.core.registry_names import READONLY_CODE_TOOL_SPECS
from tools.core.tool_policy import PolicyContext
from tools.core.tool_policy import ResultCeilingPolicy
from tools.core.tool_policy import ToolPolicy
from tools.core.tool_policy import ToolPolicyChain
from tools.core.tool_policy import build_default_chain
from tools.core.tool_policy import build_result_ceiling

__all__ = [
    "BOARD_TOOLS",
    "SUBAGENT_TOOLS",
    "CHAT_RENAME_TOOL_SPEC",
    "CODE_TOOLS",
    "CODE_TOOL_SPECS",
    "CORE_TOOL_SPECS",
    "FEATURE_CARD_TOOLS",
    "FEATURE_TOOLS",
    "GOAL_CARD_TOOLS",
    "PROGRESS_UPDATE_TOOL_SPEC",
    "READONLY_CODE_TOOL_SPECS",
    "READ_IMAGE_TOOL_SPEC",
    "PolicyContext",
    "ResultCeilingPolicy",
    "ToolOutcome",
    "ToolPolicy",
    "ToolPolicyChain",
    "api_spec",
    "api_specs",
    "build_default_chain",
    "build_result_ceiling",
    "make_execute_tool",
    "make_tool_metadata",
]
