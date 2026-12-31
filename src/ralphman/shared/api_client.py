"""OpenAI-compatible API access: raw requests, model resolution, chat.

This is the shared canonical copy, seeded from the v2 loop's former
vendored ``api.py`` (raw requests and chat) with ``resolve_model``
ported from ``ralph/api.py``. It is registry-neutral: :func:`chat` takes the
tool list as a required ``tools`` parameter, so this module never
imports a tool registry or any of ``ralph/``, ``ralphman/`` (including
``ralphman.loop``). Its only ``tools`` import is the pure derivation
helper ``tools.core.api_spec`` (no registry, no I/O), used to strip
internal-only spec keys from the payload.
"""

from __future__ import annotations

import json
import logging
import os
import socket
import sys
import time
from threading import Lock
import urllib.error
import urllib.request

from shared import reasoning
from shared.clock import RealClock
from shared.model_cache import ModelCache

# The repo root (three levels up from ``src/ralphman/shared/``) holds the
# ``tools`` package; make it importable when the module is loaded
# directly. ``api_spec`` is a pure derivation helper, not a registry
# import (this module stays registry-neutral — it never imports a tool
# registry).
_WORKSPACE_ROOT = os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
if _WORKSPACE_ROOT not in sys.path:
    sys.path.insert(0, _WORKSPACE_ROOT)

from tools.core.api_spec import api_spec  # noqa: E402

logger = logging.getLogger("shared.api_client")


class ModelResolutionError(RuntimeError):
    """Raised when no model can be resolved for a request.

    This replaces the former ``SystemExit``: a library raising
    ``SystemExit`` inside the scheduler's worker thread kills the thread
    silently, so callers (the loop engine, the chat engine, the CLI) get
    a proper exception they can catch and report instead.
    """


def api_request(
    base_url: str,
    path: str,
    api_key: str,
    payload: dict | None = None,
    timeout: float = 600,
    clock=None,
) -> dict:
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    last_error: Exception | None = None
    # Time seam: the exponential backoff sleep goes through the clock.
    # ``None`` — the production default — keeps RealClock,
    # byte-identical to the former direct time.sleep call.
    sleeper = clock if clock is not None else RealClock()

    for attempt in range(4):
        request = urllib.request.Request(
            base_url.rstrip("/") + path,
            data=body,
            method="POST" if body is not None else "GET",
            headers={
                "Content-Type": "application/json",
                **({"Authorization": f"Bearer {api_key}"} if api_key else {}),
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:2000]
            last_error = RuntimeError(f"HTTP {exc.code} from {path}: {detail}")
            if exc.code not in (429, 500, 502, 503, 504) or attempt == 3:
                break
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            last_error = exc
            if attempt == 3:
                break
        sleeper.sleep(2**attempt)

    raise RuntimeError(f"request to {base_url.rstrip('/')}{path} failed: {last_error}")


def _strip_tool_message_images(messages: list[dict]) -> list[dict]:
    """Defensively strip images from ``tool``-role messages.

    The OpenAI-compatible tool-result shape has no supported image
    channel, so a tool-role message carrying images would be sent in an
    unsupported form. The engines gate tool-result images by provider
    capability so this should never fire; the strip is the last-resort
    guarantee that the payload never carries it. Images arrive in two
    shapes: the ``attachments`` list (dropped entirely) and an
    OpenAI-style content array carrying ``image_url`` parts (the chat
    resume view rebuilds messages from their stored form) — the array
    is flattened to its ``text`` parts. A stripped message keeps its
    text content. Stripping is logged at debug — reaching here means an
    upstream gate was bypassed.
    """
    stripped: list[dict] = []
    for message in messages:
        if message.get("role") != "tool":
            stripped.append(message)
            continue
        count = 0
        cleaned = message
        if message.get("attachments"):
            count += len(message["attachments"])
            cleaned = {k: v for k, v in cleaned.items()
                       if k != "attachments"}
        content = cleaned.get("content")
        if isinstance(content, list) and any(
                isinstance(part, dict) and part.get("type") == "image_url"
                for part in content):
            count += sum(1 for part in content
                         if isinstance(part, dict)
                         and part.get("type") == "image_url")
            text = "".join(
                part.get("text") or "" for part in content
                if isinstance(part, dict) and part.get("type") == "text")
            cleaned = dict(cleaned)
            cleaned["content"] = text
        if count:
            logger.debug(
                "stripping %d tool-result image(s) from the "
                "tool message (id=%r): the OpenAI-compatible "
                "tool-result shape does not support images",
                count, cleaned.get("tool_call_id"))
        stripped.append(cleaned)
    return stripped


def resolve_model(base_url: str, api_key: str, requested: str,
                  clock=None) -> str:
    if requested:
        return requested
    response = api_request(base_url, "/models", api_key, clock=clock)
    models = response.get("data") or response.get("models") or []
    if not models:
        raise ModelResolutionError(
            f"no models available at {base_url.rstrip('/')}; "
            "configure a model in settings or pass --model")
    return str(models[0]["id"])


#: Cache of resolved default models, keyed by normalised ``base_url``.
#: The cache/dict/lock and the cached-resolve semantics come from the
#: shared :mod:`shared.model_cache` wrapper; this module owns its OWN
#: cache (its ``resolve_model`` resolves the OpenAI-ish ``/models``
#: endpoint), and :func:`clear_model_cache` clears only it. The loop
#: calls :func:`chat` once per iteration; without the cache every call
#: would pay an extra ``/models`` round-trip. Settings changes are rare
#: and a server restart clears the cache — call :func:`clear_model_cache`
#: after changing settings if you need the new value picked up without
#: a restart.
_model_cache: dict[str, str] = {}
_model_cache_lock = Lock()
_model_cache_obj = ModelCache(_model_cache, _model_cache_lock,
                              resolve_model)


def clear_model_cache() -> None:
    """Drop every cached resolved model (e.g. after a settings change)."""
    _model_cache_obj.clear()


def _resolve_cached_model(base_url: str, api_key: str,
                          clock=None) -> str:
    """Resolve the default model for ``base_url``, caching per endpoint.

    Delegates to this module's :class:`~shared.model_cache.ModelCache`
    instance (lock held across the resolve round-trip).
    """
    return _model_cache_obj.resolve(base_url, api_key, clock=clock)


#: Response token cap. Large file writes (a full test module, say) can
#: easily exceed 4096 tokens; a cap that low truncates the model
#: mid-tool-call and the loop sees an unparseable message. 16384 leaves
#: room for whole-file writes in one response.
DEFAULT_MAX_TOKENS = 16384

#: Temperature is deliberately not a user setting yet; the clients
#: support it as a correct parameter. When unset the field is omitted
#: from the wire payload and the model's own default sampling applies
#: (no hardcoded zero).
DEFAULT_TOOL_CHOICE = "auto"


def chat(base_url: str, api_key: str, model: str, messages: list[dict],
         tools: list[dict],
         max_tokens: int = DEFAULT_MAX_TOKENS,
         temperature: float | None = None,
         tool_choice: str = DEFAULT_TOOL_CHOICE,
         reasoning_effort: str | None = None,
         clock=None,
         *, anthropic_thinking_budgets=None) -> dict:
    # ``anthropic_thinking_budgets`` is accepted-and-ignored: the
    # router passes caller kwargs uniformly across dialects, and this
    # dialect has no Anthropic-style budget concept.
    if not model:
        # No model configured: resolve the endpoint's first model (once
        # per base_url, cached) so every caller gets the fallback.
        model = _resolve_cached_model(base_url, api_key, clock=clock)
    payload = {
        "model": model,
        # Defensive: tool-result images are never supported on this
        # path (the engines gate them by capability); strip any
        # that leaked through rather than send an unsupported shape.
        "messages": _strip_tool_message_images(messages),
        "tools": [api_spec(tool) for tool in tools],
        "tool_choice": tool_choice,
        "max_tokens": max_tokens,
    }
    # Reasoning is sent only when an effort level is set; ``None``
    # (unset) leaves no reasoning field on the wire. The effort string
    # is translated by the shared mapping module, never passed through
    # raw. Temperature resolution (omitted when reasoning is enabled)
    # lives in that module.
    if reasoning_effort is not None:
        payload.update(reasoning.openai_reasoning_fields(reasoning_effort))
    resolved_temperature = reasoning.resolve_temperature(
        temperature, reasoning_effort)
    # Temperature is sent only when supplied; a supplied 0 reaches the
    # wire verbatim (omission, not falsiness, is the rule).
    if resolved_temperature is not None:
        payload["temperature"] = resolved_temperature
    response = api_request(
        base_url,
        "/chat/completions",
        api_key,
        payload,
        clock=clock,
    )
    choices = response.get("choices") or []
    if not choices:
        raise RuntimeError(f"no choices in response: {response}")
    message = dict(choices[0].get("message") or {})
    # Surface the response's ``usage`` object (prompt/completion/total
    # token counts) alongside the assistant message so callers can see
    # context consumption. The raw dict is attached verbatim; when the
    # response omits ``usage`` the key is set to None ("unknown") so
    # consumers can distinguish it from a real zero. Callers that only
    # read ``content``/``tool_calls`` are unaffected.
    message["usage"] = response.get("usage")
    # Surface ``finish_reason`` alongside content/tool_calls so a
    # response truncated at the token cap (or ended for another
    # reason) is visible after the fact instead of being inferred
    # from the content. Same additive contract as ``usage``:
    # callers reading only ``content``/``tool_calls`` are unaffected,
    # and the key is set to None when the response omits it.
    message["finish_reason"] = choices[0].get("finish_reason")
    return message

