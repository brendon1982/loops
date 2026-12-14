"""Provider-aware dispatch onto the shared chat clients.

The ``provider`` setting selects the API dialect every surface talks
to: ``"openai-compatible"`` routes to :mod:`shared.api_client` (the
endpoint's ``/chat/completions``), ``"anthropic"`` routes to
:mod:`shared.anthropic_client` (the Messages API). Both clients
implement the same :func:`chat` contract and return the same
normalised message shape, so call sites are provider-blind: they pass
the provider value through and never learn which dialect answered.

The resolver is deliberately thin — no HTTP, no translation, no
retry logic of its own; it only picks the client and fills in the API
key for the anthropic path (``ANTHROPIC_API_KEY`` first, via
:func:`shared.anthropic_client.api_key_from_env`). The clients are
referenced through their module objects so tests that patch
``shared.api_client.chat`` (or the anthropic twin) keep working.

Unknown or missing provider values fall back to the openai-compatible
client: the historical default must keep working even if a settings
file carries a stale or unrecognised value.
"""

from __future__ import annotations

from shared import anthropic_client, api_client

#: The provider value that selects the Anthropic Messages API.
ANTHROPIC = "anthropic"

#: The provider value (and fallback) for OpenAI-compatible endpoints.
OPENAI_COMPATIBLE = "openai-compatible"


def chat(base_url: str, api_key: str, model: str, messages: list[dict],
         tools: list[dict] | None = None, provider: str | None = None,
         **kwargs) -> dict:
    """One non-streaming chat turn, dispatched by ``provider``.

    ``provider == "anthropic"`` routes to
    :func:`shared.anthropic_client.chat` (the API key is resolved
    ``ANTHROPIC_API_KEY``-first when the caller's key is empty);
    anything else routes to :func:`shared.api_client.chat` with the
    caller's key unchanged. ``tools`` defaults to ``None``: the
    openai-compatible client receives ``[]`` (its ``tools`` parameter
    is required), the anthropic client treats ``None`` as "no tools".
    All remaining keyword arguments (``max_tokens``, ``temperature``,
    ``tool_choice``) pass through to the selected client unchanged.
    """
    if (provider or "").strip() == ANTHROPIC:
        return anthropic_client.chat(
            base_url, api_key or anthropic_client.api_key_from_env(),
            model, messages, tools=tools, **kwargs)
    return api_client.chat(
        base_url, api_key, model, messages, tools=tools or [], **kwargs)
