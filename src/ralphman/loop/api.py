"""OpenAI-compatible API access for the v2 loop: a thin binding.

The HTTP/retry logic, model resolution, and chat plumbing live in
:mod:`shared.api_client` (the shared canonical copy). This module only
wraps :func:`chat` and re-exports the names the engine and tests import
from ``ralphman.loop.api``, so ``ralphman/loop/engine.py`` call sites
stay unchanged.

The tool list is no longer pre-bound at import: the engine computes the
provider-gated list per turn (see :func:`tools.feature_board.loop_registry_v2.
tools_for`) and passes it as ``tools=``; :func:`chat` defaults to the
conservative :data:`tools.feature_board.loop_registry_v2.TOOLS` when the caller
omits it.
"""

from __future__ import annotations

from ralphman.shared import api_router
from ralphman.shared.api_client import (
    DEFAULT_MAX_TOKENS,
    DEFAULT_TOOL_CHOICE,
    ModelResolutionError,
    api_request,
    clear_model_cache,
    resolve_model,
)
from tools.feature_board.loop_registry_v2 import TOOLS, tools_for


def chat(base_url: str, api_key: str, model: str, messages: list[dict],
         tools: list | None = None, provider: str | None = None,
         **kwargs) -> dict:
    """One v2-loop chat turn: the provider-aware resolver.

    ``tools`` defaults to the conservative v2 registry list
    (:data:`TOOLS`); the engine passes the provider-gated list
    (:func:`tools_for`) per turn. Call sites keep the old
    ``chat(base_url, api_key, model, messages, ...)`` signature and
    pass ``provider=`` through to the resolver.
    """
    return api_router.chat(
        base_url, api_key, model, messages,
        tools=TOOLS if tools is None else tools,
        provider=provider, **kwargs)


__all__ = [
    "DEFAULT_MAX_TOKENS",
    "DEFAULT_TOOL_CHOICE",
    "TOOLS",
    "ModelResolutionError",
    "api_request",
    "chat",
    "clear_model_cache",
    "resolve_model",
    "tools_for",
]
