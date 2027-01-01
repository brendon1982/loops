"""Chat tool registry: the tool set offered to the RalphMan chat.

``ralphman/chat_engine.py`` imports ``TOOLS``, ``execute_tool``, and
``tool_metadata`` from here. The dispatch logic and tool implementations
are shared with the loop registry via ``tools/core.py``; this module only
decides which tools the chat sees.

The base set is the core tools plus the board tools (``goal_list``,
``goal_read``, ``goal_create``, ``goal_update``, ``goal_delete``,
``goal_move``, ``board_history``, ``goal_events``, ``board_query``,
``board_stats``, ``board_search``, ``goal_tag``, ``goal_link``,
``goal_comment``, ``goal_watch``, ``feature_link``, ``feature_watch``)
— the board tools are registered here ONLY; the loop registry
(``tools/loop_registry.py``) must not include them. One tool is gated on provider capabilities:
``read_image`` appears in ``tools_for(capabilities)`` only when the
provider accepts images in tool results (``shared/
provider_capabilities.py``). The module-level ``TOOLS`` is the
conservative (gated-tools-excluded) list; engines that know the
provider should call ``tools_for``.
"""

from __future__ import annotations

from tools.support.browser_tools import BROWSER_TOOL_SPECS
from tools.feature_board.goal_comment import GOAL_COMMENT_TOOL_SPECS
from tools.board_insight import BOARD_INSIGHT_TOOL_SPECS
from tools.feature_board.goal_link import GOAL_LINK_TOOL_SPECS
from tools.feature_board.board_query import BOARD_QUERY_TOOL_SPECS
from tools.feature_board.board_search import BOARD_SEARCH_TOOL_SPECS
from tools.feature_board.goal_tag import GOAL_TAG_TOOL_SPECS
from tools.feature_board.goal_tools import GOAL_CORE_TOOL_SPECS
from tools.feature_board.goal_watch import GOAL_WATCH_TOOL_SPECS
from tools.chat_support.chat_rename import TOOL_SPEC as CHAT_RENAME_SPEC
from tools.chat_support.chat_scope import TOOL_SPEC as CHAT_SCOPE_SPEC
from tools.chat_support.compact import TOOL_SPEC as COMPACT_SPEC
from tools.file_tools.read_skill import TOOL_SPEC as READ_SKILL_SPEC
from tools.core import (CORE_TOOL_SPECS, CODE_TOOL_SPECS, ToolOutcome,
                        build_default_chain, make_execute_tool,
                        make_tool_metadata)
from ralphman.shared.provider_capabilities import (
    CONSERVATIVE_CAPABILITIES,
    ProviderCapabilities,
)
from tools.core import READ_IMAGE_TOOL_SPEC
from tools.feature_board.feature_link import FEATURE_LINK_TOOL_SPECS
from tools.feature_board.feature_tools import FEATURE_TOOL_SPECS
from tools.feature_board.feature_watch import FEATURE_WATCH_TOOL_SPECS
from tools.subagent.specs import (TOOL_SPEC_SUBAGENT,
                                   TOOL_SPEC_SUBAGENT_TRANSCRIPT)

def _base_specs() -> list:
    """The chat tool specs that do not depend on provider capabilities.

    Append new chat-only tool specs here (board tools included) when
    they land.
    """
    return (list(CORE_TOOL_SPECS) + list(CODE_TOOL_SPECS)
            + list(GOAL_CORE_TOOL_SPECS)
            + list(BOARD_INSIGHT_TOOL_SPECS) + list(BOARD_QUERY_TOOL_SPECS)
            + list(BOARD_SEARCH_TOOL_SPECS) + list(GOAL_TAG_TOOL_SPECS)
            + list(GOAL_LINK_TOOL_SPECS) + list(GOAL_COMMENT_TOOL_SPECS)
            + list(GOAL_WATCH_TOOL_SPECS) + list(FEATURE_TOOL_SPECS)
            + list(FEATURE_LINK_TOOL_SPECS)
            + list(FEATURE_WATCH_TOOL_SPECS)
            + [CHAT_RENAME_SPEC, CHAT_SCOPE_SPEC, COMPACT_SPEC,
               READ_SKILL_SPEC, TOOL_SPEC_SUBAGENT,
               TOOL_SPEC_SUBAGENT_TRANSCRIPT]
            + list(BROWSER_TOOL_SPECS))


def tools_for(capabilities: ProviderCapabilities) -> list:
    """The chat tool list for a provider's capabilities.

    The ``read_image`` slot is included only when the provider accepts
    images in tool results (``tool_result_images``); otherwise the
    conservative list (no ``read_image``) is returned.
    """
    specs = _base_specs()
    if capabilities.tool_result_images:
        specs = specs + [READ_IMAGE_TOOL_SPEC]
    return specs


#: The conservative default (no capability-gated tools) so existing
#: imports and tests keep working; engines that know the provider
#: should call :func:`tools_for` instead.
TOOLS = tools_for(CONSERVATIVE_CAPABILITIES)

#: Dispatch and labelling are built on the full superset: a spec not in
#: a call's tool list is already reported as unknown by the factories,
#: so routing through the superset never leaks a gated tool into a
#: capability-gated session's visible list.
_ALL_SPECS = TOOLS + [READ_IMAGE_TOOL_SPEC]

#: The chat's default tool-policy chain (the cross-tool result
#: ceiling; see ``tools/core/tool_policy.py``). The ceiling values are
#: resolved PER CALL from the turn's settings at dispatch time (the
#: registry cannot see a turn's settings dict at import); this chain
#: is the member list every call runs through, and callers may pass a
#: differently-configured chain per call instead.
default_policy_chain = build_default_chain("chat")

execute_tool = make_execute_tool(_ALL_SPECS, board_tools=True,
                                 policy_chain=default_policy_chain)
tool_metadata = make_tool_metadata(_ALL_SPECS, board_tools=True)

__all__ = [
    "TOOLS",
    "ToolOutcome",
    "default_policy_chain",
    "execute_tool",
    "tool_metadata",
    "tools_for",
]
