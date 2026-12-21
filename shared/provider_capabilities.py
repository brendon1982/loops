"""Provider capabilities: a hard-coded, network-free capability table.

Each API dialect the app can talk to differs in what it accepts in a
conversation. This module maps a provider name (the ``provider``
setting) to a frozen :class:`ProviderCapabilities` so the registries and
engines can ask "does this provider support X?" before offering a
feature — without probing the network or guessing at runtime.

Capabilities
------------

``tool_result_images``
    Whether the provider accepts images in tool-result content. Drives
    the ``read_image`` slot in the chat and v2-loop registries: the
    spec is only offered when this is ``True``.

Unknown or missing providers get :data:`CONSERVATIVE_CAPABILITIES`
(every capability ``False``): a dialect we have never characterized
must never be offered a feature it might reject. There is deliberately
no runtime probing — the table is the single source of truth and lives
here.
"""

from __future__ import annotations

from dataclasses import dataclass

#: The provider value that selects the Anthropic Messages API. Mirrors
#: ``shared.api_router.ANTHROPIC``; kept local so this module stays a
#: leaf with no imports inside ``shared``.
_ANTHROPIC = "anthropic"

#: The provider value that selects the OpenAI Responses API. Mirrors
#: ``shared.api_router.OPENAI_RESPONSES`` (kept local for the same
#: reason).
_OPENAI_RESPONSES = "openai-responses"


@dataclass(frozen=True)
class ProviderCapabilities:
    """What one provider's API dialect supports.

    Frozen: capabilities are a static property of the dialect, decided
    in the table below — never mutated per request or per session.
    """

    #: The provider accepts images in tool-result content (the
    #: ``read_image`` slot in the registries).
    tool_result_images: bool = False


#: The most conservative set: every capability off. Unknown providers
#: (stale settings values, future dialects this module has not seen)
#: get this set, so an uncharacterized provider is never offered a
#: feature that might fail.
CONSERVATIVE_CAPABILITIES = ProviderCapabilities(
    tool_result_images=False,
)

#: The hard-coded capability table. One entry per known dialect. Two
#: dialects accept images in tool results: the Anthropic Messages API,
#: and the OpenAI Responses API (spike-verified: a
#: ``function_call_output`` item's content array carries ``input_image``
#: parts — see :mod:`shared.responses_client`).
_PROVIDER_CAPABILITIES = {
    _ANTHROPIC: ProviderCapabilities(tool_result_images=True),
    _OPENAI_RESPONSES: ProviderCapabilities(tool_result_images=True),
}


def capabilities_for(provider: str | None) -> ProviderCapabilities:
    """Return the capabilities of ``provider``.

    The lookup is case- and whitespace-insensitive (matching the
    provider dispatch in ``shared.api_router``). An unknown, empty, or
    ``None`` provider returns :data:`CONSERVATIVE_CAPABILITIES` — the
    safest possible set, because offering a capability a provider
    rejects is worse than withholding a feature it supports.
    """
    key = (provider or "").strip().lower()
    return _PROVIDER_CAPABILITIES.get(key, CONSERVATIVE_CAPABILITIES)


__all__ = [
    "CONSERVATIVE_CAPABILITIES",
    "ProviderCapabilities",
    "capabilities_for",
]
