"""OpenAI-compatible API access for the v2 loop: a thin binding.

The HTTP/retry logic, model resolution, and chat plumbing live in
:mod:`shared.api_client` (the shared canonical copy). This module only
binds the v2 loop's tool registry (:data:`tools.loop_registry_v2.TOOLS`)
into :func:`chat` and re-exports the names the engine and tests import
from ``ralphman.loop.api``, so ``ralphman/loop/engine.py`` call sites stay unchanged.
"""

from __future__ import annotations

from functools import partial

from shared import api_router
from shared.api_client import (
    DEFAULT_MAX_TOKENS,
    DEFAULT_TEMPERATURE,
    DEFAULT_TOOL_CHOICE,
    ModelResolutionError,
    api_request,
    clear_model_cache,
    resolve_model,
)
from tools.loop_registry_v2 import TOOLS

#: The v2 chat binding: the provider-aware resolver
#: :func:`shared.api_router.chat` with ``tools`` pre-bound to the v2
#: loop registry (core tools + ``progress_update``, no board tools).
#: Call sites keep the old ``chat(base_url, api_key, model, messages,
#: ...)`` signature and pass ``provider=`` through to the resolver.
chat = partial(api_router.chat, tools=TOOLS)

__all__ = [
    "api_request",
    "clear_model_cache",
    "resolve_model",
    "ModelResolutionError",
    "chat",
    "DEFAULT_MAX_TOKENS",
    "DEFAULT_TEMPERATURE",
    "DEFAULT_TOOL_CHOICE",
    "TOOLS",
]
