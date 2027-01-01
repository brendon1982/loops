"""The subagent tool registry: the tool set offered to a subagent run.

A subagent is a scoped, board-aware worker spawned by a parent; this
registry decides what it sees. The set is the core tools, the code
tools, the browser tools, the read-only board subset (``goal_list``,
``goal_read`` — no board write tools, no watch tools), the board
insight/query/search read tools, and the subagent's own tool:
``subagent_report`` (the REQUIRED final act of a run).

Deliberate exclusions (the parent-facing tools belong to other
registries): no ``subagent`` spawn tool (it comes with the wiring), no
``subagent_transcript`` (chat-only: the parent that spawned a run — or
a human — reads its transcript; sibling runs are ignorant of each
other), no board write tools
(``goal_create``/``goal_update``/... /``feature_*``), no watch tools, no
``progress_update``, no ``compact`` (the runner picks the compaction
strategy), and no chat-only tools (``chat_rename``/
``set_workspace_scope``). ``read_skill`` IS registered: the runner
wires it with the ``subagent`` consumer's enable map (everything off
by default — the user opts a skill in).

One tool is gated on provider capabilities: ``read_image`` appears in
``tools_for(capabilities)`` only when the provider accepts images in
tool results (``shared/provider_capabilities.py``). The module-level
``TOOLS`` is the conservative (gated-tools-excluded) list; the
subagent runner should call ``tools_for``. The dispatch logic and tool
implementations stay shared with the other registries via
``tools/core.py``; this module only decides which tools the subagent
sees. ``ralphman/subagent/runner.py`` runs it: every dispatch carries
the per-run host session identity (``subagent:<run_id>``, built in
``ralphman/subagent/tools_exec.py``) so the browser tools bind a lease
owned by that run.
"""

from __future__ import annotations

from ralphman.shared.provider_capabilities import (
    CONSERVATIVE_CAPABILITIES,
    ProviderCapabilities,
)
from tools.board_insight import BOARD_INSIGHT_TOOL_SPECS
from tools.feature_board.board_query import BOARD_QUERY_TOOL_SPECS
from tools.feature_board.board_search import BOARD_SEARCH_TOOL_SPECS
from tools.support.browser_tools import BROWSER_TOOL_SPECS
from tools.core import (
    CODE_TOOL_SPECS,
    CORE_TOOL_SPECS,
    READ_IMAGE_TOOL_SPEC,
    ToolOutcome,
    build_default_chain,
    make_execute_tool,
    make_tool_metadata,
)
from tools.feature_board.goal_specs import GOAL_READ_ONLY_TOOL_SPECS
from tools.file_tools.read_skill import TOOL_SPEC as READ_SKILL_TOOL_SPEC
from tools.subagent import SUBAGENT_OWN_TOOL_SPECS


def _base_specs() -> list:
    """The subagent tool specs that do not depend on capabilities."""
    return (list(CORE_TOOL_SPECS) + list(CODE_TOOL_SPECS)
            + list(BROWSER_TOOL_SPECS)
            + list(GOAL_READ_ONLY_TOOL_SPECS)
            + list(BOARD_INSIGHT_TOOL_SPECS)
            + list(BOARD_QUERY_TOOL_SPECS)
            + list(BOARD_SEARCH_TOOL_SPECS)
            + list(SUBAGENT_OWN_TOOL_SPECS)
            + [READ_SKILL_TOOL_SPEC])


def tools_for(capabilities: ProviderCapabilities) -> list:
    """The subagent tool list for a provider's capabilities.

    The ``read_image`` slot is included only when the provider accepts
    images in tool results (``tool_result_images``); otherwise the
    conservative list (no ``read_image``) is returned.
    """
    specs = _base_specs()
    if capabilities.tool_result_images:
        specs = specs + [READ_IMAGE_TOOL_SPEC]
    return specs


#: The conservative default (no capability-gated tools); the subagent
#: runner should call :func:`tools_for` with the configured provider's
#: capabilities.
TOOLS = tools_for(CONSERVATIVE_CAPABILITIES)

#: Dispatch and labelling are built on the full superset: a spec not in
#: a call's tool list is already reported as unknown by the factories,
#: so routing through the superset never leaks a gated tool into a
#: capability-gated session's visible list. ``board_tools=True`` makes
#: the read-only board names routable (the same chat-registry contract)
#: while the registry's ``TOOLS`` list still decides visibility.
_ALL_SPECS = TOOLS + [READ_IMAGE_TOOL_SPEC]

#: The subagent's default tool-policy chain (the cross-tool result
#: ceiling; see ``tools/core/tool_policy.py``). The ceiling values are
#: resolved PER CALL from the run's settings projection at dispatch
#: time; the runner may pass a differently-configured chain per run
#: instead.
default_policy_chain = build_default_chain("subagent")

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
