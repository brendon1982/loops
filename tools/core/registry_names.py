"""Tool-name sets and spec aliases shared by the core factories.

The registries (``tools/chat_support/chat_registry.py``,
``tools/feature_board/loop_registry_v2.py``) build their ``TOOLS`` lists
from the spec aliases here; ``tools/core/dispatch.py`` and
``tools/core/metadata.py`` route the board/feature tool names through the
frozensets here. One source per tool vocabulary: registries, dispatch, and
metadata routing all read the same sets, so a new tool lands everywhere it
belongs the moment it is added here.
"""

from __future__ import annotations

from tools.chat_support.chat_rename import TOOL_SPEC as CHAT_RENAME_SPEC
from tools.code_tools.code_edit_node import TOOL_SPEC as CODE_EDIT_NODE_SPEC
from tools.code_tools.code_search_def import TOOL_SPEC as CODE_SEARCH_DEF_SPEC
from tools.code_tools.code_search_node import TOOL_SPEC as CODE_SEARCH_NODE_SPEC
from tools.code_tools.code_outline import TOOL_SPEC as CODE_OUTLINE_SPEC
from tools.code_tools.code_symbol_at import TOOL_SPEC as CODE_SYMBOL_AT_SPEC
from tools.code_tools.code_wrap_node import TOOL_SPEC as CODE_WRAP_NODE_SPEC
from tools.file_tools.edit_file import TOOL_SPEC as EDIT_FILE_SPEC
from tools.subagent.specs import TOOL_SPEC_SUBAGENT
from tools.feature_board.progress_update import TOOL_SPEC as PROGRESS_UPDATE_SPEC
from tools.file_tools.read_file import TOOL_SPEC as READ_FILE_SPEC
from tools.file_tools.read_image import TOOL_SPEC as READ_IMAGE_SPEC
from tools.file_tools.run_command import TOOL_SPEC as RUN_COMMAND_SPEC
from tools.file_tools.search_file import TOOL_SPEC as SEARCH_FILE_SPEC
from tools.file_tools.write_file import TOOL_SPEC as WRITE_FILE_SPEC

#: The core tools every registry starts from (including
#: ``search_file``).
CORE_TOOL_SPECS = [RUN_COMMAND_SPEC, READ_FILE_SPEC, WRITE_FILE_SPEC,
                   EDIT_FILE_SPEC, SEARCH_FILE_SPEC]

#: The Tree-sitter code tools. The full set (including the write tools
#: ``code_edit_node`` / ``code_wrap_node``) is registered in the loop
#: registry (``tools/feature_board/loop_registry_v2.py``) and the chat registry — the
#: agent building code needs them.
CODE_TOOL_SPECS = [CODE_OUTLINE_SPEC, CODE_SYMBOL_AT_SPEC,
                   CODE_SEARCH_DEF_SPEC, CODE_SEARCH_NODE_SPEC,
                   CODE_EDIT_NODE_SPEC, CODE_WRAP_NODE_SPEC]

#: The read-only Tree-sitter code tools: the four inspection tools
#: that exclude the write tools (``code_edit_node``, ``code_wrap_node``).
READONLY_CODE_TOOL_SPECS = [CODE_OUTLINE_SPEC, CODE_SYMBOL_AT_SPEC,
                            CODE_SEARCH_DEF_SPEC, CODE_SEARCH_NODE_SPEC]

#: The code tool names, for dispatch and metadata routing.
CODE_TOOLS = frozenset(spec["function"]["name"] for spec in CODE_TOOL_SPECS)

#: The ``read_image`` slot: offered to the chat and v2-loop registries
#: only when the provider accepts images in tool results (see
#: ``shared.provider_capabilities``). Spec only for now — the
#: implementation lands with the image-loading work.
READ_IMAGE_TOOL_SPEC = READ_IMAGE_SPEC

#: The v2 loop's extra tool: the progress record lives in the goal
#: database and is updated through this tool (goal C). Registered in
#: ``tools/feature_board/loop_registry_v2.py`` only — the chat and review
#: registries must never see it.
PROGRESS_UPDATE_TOOL_SPEC = PROGRESS_UPDATE_SPEC

#: The chat's extra tool: renames the chat the current turn is running
#: in. Registered in ``tools/chat_support/chat_registry.py`` only — the loop
#: registries must never see it.
CHAT_RENAME_TOOL_SPEC = CHAT_RENAME_SPEC

#: The board-registry tool names the registry is wired for: the
#: card-scoped goal tools (`goal_*`) plus the board-wide tools
#: (`board_history`, `board_stats`, `board_query`, `board_search`).
#: The names are listed here so `execute_tool()` and `tool_metadata()`
#: can route them. Board tools are registered in the chat registry only.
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
    "feature_link",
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
    "feature_link",
    "feature_watch",
})

#: The subagent spawn tool: chat-registry only (the loop registries
#: must never see it). Listed here so ``execute_tool()`` and
#: ``tool_metadata()`` can route it, and so the park seam's
#: ``PARKABLE_TOOL_NAMES`` membership stays visible from one place.
SUBAGENT_TOOLS = frozenset({"subagent"})

#: The combined board-tool vocabulary: the goal tools plus the feature
#: tools, exactly as the chat engine's prompt-assembly gates read them
#: (the "does this tool set include a board tool?" question). Deriving
#: the gate from this union instead of a hand-written tuple here or in
#: the engine keeps the gate on the same source the dispatch and
#: metadata factories route on: a new board tool added to either set
#: above is inside the gate the moment it lands.
BOARD_TOOL_NAMES = BOARD_TOOLS | FEATURE_TOOLS


def has_board_tool(specs) -> bool:
    """Whether ``specs`` contains at least one board tool.

    ``specs`` is any iterable of tool specs (the chat registry's
    ``TOOLS`` / ``tools_for`` lists, or the API-view dicts built from
    them); each spec's name is read from ``spec["function"]["name"]``
    with a plain-string fallback. Membership is decided by
    :data:`BOARD_TOOL_NAMES` (the ``BOARD_TOOLS | FEATURE_TOOLS``
    union), the single authoritative source for "is this a board
    tool?" - so adding a board tool to either frozenset keeps the
    prompt-assembly gates in sync without touching them.
    """
    for spec in specs or []:
        if isinstance(spec, dict):
            name = (spec.get("function") or {}).get("name", "")
        else:
            name = str(spec)
        if name in BOARD_TOOL_NAMES:
            return True
    return False


def has_subagent_tool(specs) -> bool:
    """Whether ``specs`` contains the subagent spawn tool.

    ``specs`` is any iterable of tool specs (the chat registry's
    ``TOOLS`` / ``tools_for`` lists, or the API-view dicts built from
    them); each spec's name is read from ``spec["function"]["name"]``
    with a plain-string fallback. Membership is decided by
    :data:`SUBAGENT_TOOLS`, the single authoritative source for "is
    this the subagent tool?" - so renaming or extending the set keeps
    any prompt-assembly gate in sync without touching callers.
    """
    for spec in specs or []:
        if isinstance(spec, dict):
            name = (spec.get("function") or {}).get("name", "")
        else:
            name = str(spec)
        if name in SUBAGENT_TOOLS:
            return True
    return False
