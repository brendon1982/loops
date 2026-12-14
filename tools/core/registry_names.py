"""Tool-name sets and spec aliases shared by the core factories.

The registries (``tools/chat_registry.py``, ``tools/loop_registry.py``,
``tools/loop_registry_v2.py``, ``tools/review_registry.py``,
``tools/consolidation_registry.py``) build their ``TOOLS`` lists from the
spec aliases here; ``tools/core/dispatch.py`` and
``tools/core/metadata.py`` route the board/feature tool names through the
frozensets here. The names are listed so the intent signatures in
``tools/intent.py`` stay in sync.
"""

from __future__ import annotations

from tools.chat_rename import TOOL_SPEC as CHAT_RENAME_SPEC
from tools.code_edit_node import TOOL_SPEC as CODE_EDIT_NODE_SPEC
from tools.code_search_def import TOOL_SPEC as CODE_SEARCH_DEF_SPEC
from tools.code_search_node import TOOL_SPEC as CODE_SEARCH_NODE_SPEC
from tools.code_outline import TOOL_SPEC as CODE_OUTLINE_SPEC
from tools.code_symbol_at import TOOL_SPEC as CODE_SYMBOL_AT_SPEC
from tools.code_wrap_node import TOOL_SPEC as CODE_WRAP_NODE_SPEC
from tools.edit_file import TOOL_SPEC as EDIT_FILE_SPEC
from tools.progress_update import TOOL_SPEC as PROGRESS_UPDATE_SPEC
from tools.read_file import TOOL_SPEC as READ_FILE_SPEC
from tools.read_image import TOOL_SPEC as READ_IMAGE_SPEC
from tools.run_command import TOOL_SPEC as RUN_COMMAND_SPEC
from tools.search_file import TOOL_SPEC as SEARCH_FILE_SPEC
from tools.write_file import TOOL_SPEC as WRITE_FILE_SPEC

#: The core tools every registry starts from (including
#: ``search_file``).
CORE_TOOL_SPECS = [RUN_COMMAND_SPEC, READ_FILE_SPEC, WRITE_FILE_SPEC,
                   EDIT_FILE_SPEC, SEARCH_FILE_SPEC]

#: The Tree-sitter code tools. The full set (including the write tools
#: ``code_edit_node`` / ``code_wrap_node``) is registered in the loop
#: registries (``tools/loop_registry.py``, ``tools/loop_registry_v2.py``)
#: and the chat registry — the agent building code needs them. The
#: review and consolidation registries must never see the write tools;
#: they get only the read-only subset (:data:`READONLY_CODE_TOOL_SPECS`).
#: ``ralph/`` (v1) imports ``tools/loop_registry.py``, so the v1 loop
#: sees them too.
CODE_TOOL_SPECS = [CODE_OUTLINE_SPEC, CODE_SYMBOL_AT_SPEC,
                   CODE_SEARCH_DEF_SPEC, CODE_SEARCH_NODE_SPEC,
                   CODE_EDIT_NODE_SPEC, CODE_WRAP_NODE_SPEC]

#: The read-only Tree-sitter code tools: the four inspection tools the
#: review and consolidation registries (``tools/review_registry.py``,
#: ``tools/consolidation_registry.py``) offer. The write tools
#: (``code_edit_node``, ``code_wrap_node``) stay excluded — reviewers
#: do not modify the workspace through the code tools.
READONLY_CODE_TOOL_SPECS = [CODE_OUTLINE_SPEC, CODE_SYMBOL_AT_SPEC,
                            CODE_SEARCH_DEF_SPEC, CODE_SEARCH_NODE_SPEC]

#: The code tool names, for dispatch/metadata routing and so the intent
#: signatures in ``tools/intent.py`` stay in sync.
CODE_TOOLS = frozenset(spec["function"]["name"] for spec in CODE_TOOL_SPECS)

#: The ``read_image`` slot: offered to the chat and v2-loop registries
#: only when the provider accepts images in tool results (see
#: ``shared.provider_capabilities``). Spec only for now — the
#: implementation lands with the image-loading work.
READ_IMAGE_TOOL_SPEC = READ_IMAGE_SPEC

#: The v2 loop's extra tool: the progress record lives in the goal
#: database and is updated through this tool (goal C). Registered in
#: ``tools/loop_registry_v2.py`` only — the v1 loop registry
#: (``tools/loop_registry.py``) must never see it.
PROGRESS_UPDATE_TOOL_SPEC = PROGRESS_UPDATE_SPEC

#: The chat's extra tool: renames the chat the current turn is running
#: in. Registered in ``tools/chat_registry.py`` only — the loop
#: registries must never see it.
CHAT_RENAME_TOOL_SPEC = CHAT_RENAME_SPEC

#: The board-registry tool names the registry is wired for: the
#: card-scoped goal tools (`goal_*`) plus the board-wide tools
#: (`board_history`, `board_stats`, `board_query`, `board_search`).
#: The names are listed here so `execute_tool()` and `tool_metadata()`
#: can route them (and so the intent signatures in `tools/intent.py`
#: stay in sync). Board tools are registered in the chat registry only.
BOARD_TOOLS = frozenset({
    "goal_list",
    "goal_read",
    "goal_create",
    "goal_update",
    "goal_delete",
    "goal_move",
    "goal_stop",
    "board_history",
    "goal_events",
    "board_query",
    "board_stats",
    "board_search",
    "goal_tag",
    "goal_link",
    "goal_comment",
    "goal_watch",
})

#: Goal tools whose intent signature is per-goal (`goal:<goal_id>`);
#: everything else in `BOARD_TOOLS` is a listing operation
#: (`board:list:<column-or-filter>`).
GOAL_CARD_TOOLS = frozenset({
    "goal_read",
    "goal_update",
    "goal_delete",
    "goal_move",
    "goal_stop",
    "board_history",
    "goal_tag",
    "goal_link",
    "goal_comment",
    "goal_watch",
})

#: The feature tool names. Registered in the chat registry
#: only, like the board tools; dispatch and labelling live in
#: ``tools/core/dispatch.py`` and ``tools/core/metadata.py``.
FEATURE_TOOLS = frozenset({
    "feature_create",
    "feature_list",
    "feature_read",
    "feature_update",
    "feature_delete",
    "feature_stop",
    "feature_pipeline",
    "pipeline_events",
    "feature_rerun_pipeline",
    "feature_watch",
})

#: Feature tools whose intent signature is per-feature
#: (`feature:<feature_id>`); the rest are listing operations
#: (`feature:list:<status-or-filter>`).
FEATURE_CARD_TOOLS = frozenset({
    "feature_read",
    "feature_update",
    "feature_delete",
    "feature_stop",
    "feature_pipeline",
    "feature_rerun_pipeline",
    "feature_watch",
})
