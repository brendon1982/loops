"""The v2 loop tool registry: the tool set offered to ``ralphman.loop``.

``ralphman/loop/engine.py`` and ``ralphman/loop/api.py`` import
``execute_tool`` and ``tool_metadata`` from here (the engine builds its
tool list per turn via ``tools_for``). This module exists so the v2
loop can offer tools (``progress_update``, goal C) that other
consumers must never see.

The base v2 tool set is the core tools plus ``progress_update``, the
loop's in-memory ``compact`` tool (the loop-flavoured spec from
``tools/chat_support/compact.py``: it collapses the iteration's message list, not
the chat's store), and ``read_skill`` (the loop consumer resolves
skills against the loop's workspace with the ``loop`` enable map).
One
tool is gated on provider capabilities: ``read_image`` appears in
``tools_for(capabilities)`` only when the provider accepts images in
tool results (``shared/provider_capabilities.py``). The module-level
``TOOLS`` is the conservative (gated-tools-excluded) list; the v2 loop
engine computes its tool list per turn via ``tools_for``. The dispatch
logic and tool implementations stay shared with the other registries
via ``tools/core.py``; this module only decides which tools the v2 loop
sees.
"""

from __future__ import annotations

from ralphman.shared.provider_capabilities import (
    CONSERVATIVE_CAPABILITIES,
    ProviderCapabilities,
)
from tools.support.browser_tools import BROWSER_TOOL_SPECS
from tools.chat_support.compact import LOOP_COMPACT_TOOL_SPEC
from tools.core import (
    CODE_TOOL_SPECS,
    CORE_TOOL_SPECS,
    PROGRESS_UPDATE_TOOL_SPEC,
    READ_IMAGE_TOOL_SPEC,
    ToolOutcome,
    build_default_chain,
    make_execute_tool,
    make_tool_metadata,
)
from tools.file_tools.read_skill import TOOL_SPEC as READ_SKILL_TOOL_SPEC

def _base_specs() -> list:
    """The v2 tool specs that do not depend on provider capabilities."""
    return list(CORE_TOOL_SPECS) + list(CODE_TOOL_SPECS) + [
        PROGRESS_UPDATE_TOOL_SPEC, LOOP_COMPACT_TOOL_SPEC,
        READ_SKILL_TOOL_SPEC] \
        + list(BROWSER_TOOL_SPECS)


def tools_for(capabilities: ProviderCapabilities) -> list:
    """The v2 loop tool list for a provider's capabilities.

    The ``read_image`` slot is included only when the provider accepts
    images in tool results (``tool_result_images``); otherwise the
    conservative list (no ``read_image``) is returned.
    """
    specs = _base_specs()
    if capabilities.tool_result_images:
        specs = specs + [READ_IMAGE_TOOL_SPEC]
    return specs


#: The conservative default (no capability-gated tools) so existing
#: imports and tests keep working; the v2 loop engine should call
#: :func:`tools_for` with the configured provider's capabilities.
TOOLS = tools_for(CONSERVATIVE_CAPABILITIES)

#: Dispatch and labelling are built on the full superset: a spec not in
#: a call's tool list is already reported as unknown by the factories,
#: so routing through the superset never leaks a gated tool into a
#: capability-gated session's visible list.
_ALL_SPECS = TOOLS + [READ_IMAGE_TOOL_SPEC]

#: The loop's default tool-policy chain (the cross-tool result
#: ceiling; see ``tools/core/tool_policy.py``). The loop engine builds
#: its own per-run chain from the engine ``Settings.tool_policy``
#: projection and passes it per call; this default keeps a
#: chain-less caller uncapped exactly as before.
default_policy_chain = build_default_chain("loop")

execute_tool = make_execute_tool(_ALL_SPECS,
                                 policy_chain=default_policy_chain)
tool_metadata = make_tool_metadata(_ALL_SPECS)

__all__ = [
    "TOOLS",
    "default_policy_chain",
    "ToolOutcome",
    "execute_tool",
    "tool_metadata",
    "tools_for",
]
