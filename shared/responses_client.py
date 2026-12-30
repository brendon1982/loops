"""Responses API access: request translation, chat, response
normalisation.

This module speaks the Responses API (``POST /v1/responses``) and
implements the same :func:`chat` contract as :mod:`shared.api_client`
so call sites are protocol-blind: they pass OpenAI-shaped messages
(``system``/``user``/``assistant``/``tool`` roles, string or array
content, ``tool_calls``) and receive the same normalised dict shape
(``{"content": str, "tool_calls": [...] or None, "usage": {...},
"finish_reason": ... or None}``). Non-streaming only: production is
non-streaming and no SSE path is implemented.

Translation in (OpenAI shape -> Responses items):

- ``system`` messages are extracted into the top-level ``instructions``
  field (the Responses input items have no ``system`` role).
- ``user``/``assistant`` string or content-array messages become
  ``{"role", "content"}`` input items; OpenAI-style ``image_url``
  parts (``data:<mime>;base64,<data>`` URLs) become ``input_image``
  parts carrying the same data URL (the wire requires the data URL;
  raw base64 is treated as a file path).
- ``assistant`` ``tool_calls`` become ``function_call`` items.
- ``tool``-role messages become ``function_call_output`` items keyed
  by ``call_id``. Image-bearing results — in either the
  ``attachments`` shape or an OpenAI-style content array with
  ``image_url`` parts — use the content-array output form (a ``text``
  part plus ``input_image`` parts): a plain string output containing a
  data URL is NOT parsed as an image by the wire. Text-only results
  stay plain strings.
- Tool specs become the FLAT form
  ``{"type": "function", "name", "description", "parameters"}`` — the
  nested ``{"function": {...}}`` form is rejected by the wire.
- ``tool_choice`` passes through: the strings ``"auto"``/``"none"``/
  ``"required"`` or the object ``{"type": "function", "name": ...}``.
- ``max_tokens`` maps to ``max_output_tokens`` on the wire (the wire
  ignores a ``max_tokens`` field).

Translation out (Responses response -> OpenAI shape):

- ``message`` items' text parts concatenate into ``content``.
- ``function_call`` items become OpenAI-shaped ``tool_calls``
  entries (``{"id", "type": "function", "function": {"name",
  "arguments"}}`` with ``arguments`` as a JSON string, matching what
  the engines' ``normalize_tool_calls`` consumes).
- ``reasoning`` items are NOT surfaced into ``content``: the current
  contract returns text content only, so the engines never see
  reasoning text. (Response-side visibility of reasoning is a
  separate concern.)
- ``status`` maps to ``finish_reason``: ``"completed"`` -> ``"stop"``,
  ``"incomplete"`` with ``incomplete_details.reason ==
  "max_output_tokens"`` -> ``"length"``; the raw ``status`` is carried
  as a ``status`` key (mirroring the anthropic client's
  ``stop_reason``/``finish_reason`` dual-key decision).
- ``usage`` is mapped to the OpenAI token-count keys
  (``prompt_tokens``/``completion_tokens``/``total_tokens``);
  ``prompt_tokens`` sums ``input_tokens`` plus
  ``input_tokens_details.cached_tokens`` (mirroring the anthropic
  client's mapping) and the cached count is exposed as
  ``prompt_tokens_details.cached_tokens``. ``output_tokens_details.
  reasoning_tokens`` is kept visible under
  ``completion_tokens_details``. Accounting decision: per the public
  API, ``output_tokens`` already includes the reasoning tokens, so
  ``completion_tokens`` is ``output_tokens`` verbatim (they are not
  added again).

The file is deliberately self-contained on the HTTP side: it reuses
the retry/backoff posture of :mod:`shared.api_client` (429/5xx and
network-error retries with exponential backoff) but shares no HTTP
helper code. The pure request-side translation lives in the sibling
module :mod:`shared.responses_translation`.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from threading import Lock

from shared import reasoning
from shared import responses_translation
from shared.clock import Clock, RealClock
from shared.model_cache import ModelCache

#: Response token cap, matching ``shared.api_client.DEFAULT_MAX_TOKENS``.
DEFAULT_MAX_TOKENS = 16384

#: HTTP status codes retried with exponential backoff, matching
#: ``shared.api_client``'s posture.
_RETRYABLE_CODES = (429, 500, 502, 503, 504)

#: Maximum number of attempts per request (1 initial + 3 retries).
_MAX_ATTEMPTS = 4

#: Default tool choice when the caller does not supply one.
DEFAULT_TOOL_CHOICE = "auto"


class ModelResolutionError(RuntimeError):
    """Raised when no model can be resolved for a request.

    Mirrors :class:`shared.api_client.ModelResolutionError`: a proper
    exception (not ``SystemExit``) so callers can catch and report it.
    """


def _request(base_url: str, path: str, api_key: str,
             payload: dict | None = None, timeout: float = 600,
             clock: Clock | None = None) -> dict:
    """Request ``{base_url}{path}`` with retries.

    ``payload`` is JSON-POSTed; ``None`` issues a GET. Retries 429/5xx
    responses and network errors with exponential backoff (1s, 2s, 4s),
    mirroring ``shared.api_client.api_request``. Raises ``RuntimeError``
    when the attempts are exhausted or the failure is not retryable.
    ``clock`` drives the backoff sleep (``None`` — the production
    default — keeps ``RealClock``); tests may inject a fake.
    """
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    url = base_url.rstrip("/") + path
    last_error: Exception | None = None
    sleeper = clock if clock is not None else RealClock()

    for attempt in range(_MAX_ATTEMPTS):
        request = urllib.request.Request(
            url,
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
            if exc.code not in _RETRYABLE_CODES or attempt == _MAX_ATTEMPTS - 1:
                break
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            last_error = exc
            if attempt == _MAX_ATTEMPTS - 1:
                break
        sleeper.sleep(2 ** attempt)

    raise RuntimeError(f"request to {url} failed: {last_error}")


def resolve_model(base_url: str, api_key: str, requested: str,
                  clock: Clock | None = None) -> str:
    """Resolve the model to use, querying ``GET /v1/models`` if needed.

    ``requested`` wins when non-empty. Otherwise the first model from
    the OpenAI-shaped models list (``{"data": [{"id", ...}], ...}``) is
    used. Raises :class:`ModelResolutionError` when no models are
    available. ``clock`` drives the retry backoff sleep.
    """
    if requested:
        return requested
    response = _request(base_url, "/v1/models", api_key, clock=clock)
    models = response.get("data") or response.get("models") or []
    if not models:
        raise ModelResolutionError(
            f"no models available at {base_url.rstrip('/')}; "
            "configure a model in settings or pass --model")
    return str(models[0]["id"])


#: Cache of resolved default models, keyed by normalised ``base_url``.
#: The cache/dict/lock and the cached-resolve semantics come from the
#: shared :mod:`shared.model_cache` wrapper; this module owns its OWN
#: cache (its ``resolve_model`` resolves the ``/v1/models`` endpoint),
#: and :func:`clear_model_cache` clears only it — other clients'
#: caches are unaffected. Without the cache every call would pay an
#: extra ``/v1/models`` round-trip. Call :func:`clear_model_cache`
#: after a settings change if the new value must be picked up without a
#: restart.
_model_cache: dict[str, str] = {}
_model_cache_lock = Lock()
_model_cache_obj = ModelCache(_model_cache, _model_cache_lock,
                              resolve_model)


def clear_model_cache() -> None:
    """Drop every cached resolved model (e.g. after a settings change)."""
    _model_cache_obj.clear()


def _resolve_cached_model(base_url: str, api_key: str,
                          clock: Clock | None = None) -> str:
    """Resolve the default model for ``base_url``, caching per endpoint.

    Delegates to this module's :class:`~shared.model_cache.ModelCache`
    instance (lock held across the resolve round-trip).
    """
    return _model_cache_obj.resolve(base_url, api_key, clock=clock)

def _normalize_response(response: dict) -> dict:
    """Normalise a Responses response into the OpenAI message shape.

    ``message`` items' text parts concatenate into ``content``
    (``reasoning`` items are deliberately NOT surfaced — the current
    contract returns text content only); ``function_call`` items
    become OpenAI-shaped ``tool_calls`` (arguments as a JSON string);
    ``usage`` is mapped to the OpenAI token-count keys. The result has
    the same shape ``shared.api_client.chat`` returns, so call sites
    are protocol-blind.
    """
    content_parts: list[dict] = []
    tool_calls: list[dict] = []
    for item in response.get("output") or []:
        if not isinstance(item, dict):
            continue
        item_type = item.get("type")
        if item_type == "message":
            for part in item.get("content") or []:
                if isinstance(part, dict) and part.get("type") == "text":
                    text = part.get("text") or ""
                    if text:
                        content_parts.append(text)
        elif item_type == "function_call":
            tool_calls.append({
                "id": item.get("call_id") or "",
                "type": "function",
                "function": {
                    "name": item.get("name", ""),
                    "arguments": item.get("arguments") or "{}",
                },
            })
        # ``reasoning`` items: intentionally skipped — reasoning text
        # must not reach the engines through ``content``.

    usage = response.get("usage") or None
    if usage is not None:
        input_tokens = usage.get("input_tokens") or 0
        cached = ((usage.get("input_tokens_details") or {})
                  .get("cached_tokens") or 0)
        prompt_tokens = input_tokens + cached
        output_tokens = usage.get("output_tokens") or 0
        reasoning_tokens = ((usage.get("output_tokens_details") or {})
                            .get("reasoning_tokens"))
        usage = {
            "prompt_tokens": prompt_tokens,
            # Accounting decision: the public API's output_tokens
            # already includes the reasoning tokens, so
            # completion_tokens is output_tokens verbatim (they are
            # not added again); reasoning_tokens stays visible below.
            "completion_tokens": output_tokens,
            "total_tokens": prompt_tokens + output_tokens,
            "prompt_tokens_details": {"cached_tokens": cached},
        }
        # reasoning_tokens is kept visible when the wire reports it;
        # the key is present exactly when the wire carried details.
        usage["completion_tokens_details"] = {
            "reasoning_tokens": reasoning_tokens}

    status = response.get("status")
    details = response.get("incomplete_details") or {}
    if status == "completed":
        finish_reason = "stop"
    elif status == "incomplete":
        finish_reason = ("length"
                         if details.get("reason") == "max_output_tokens"
                         else None)
    else:
        finish_reason = None

    return {
        "role": "assistant",
        "content": "".join(content_parts),
        "tool_calls": tool_calls or None,
        "usage": usage,
        "stop_reason": status,
        # ``finish_reason`` is the cross-dialect key the shared
        # chokepoint contract guarantees; the dialect-native spelling
        # (``status``) is carried alongside, under both ``stop_reason``
        # (the anthropic client's dual key) and ``status``.
        "finish_reason": finish_reason,
        "status": status,
    }


def chat(base_url: str, api_key: str, model: str, messages: list[dict],
         tools: list[dict] | None = None,
         max_tokens: int = DEFAULT_MAX_TOKENS,
         temperature: float | None = None,
         tool_choice: str = DEFAULT_TOOL_CHOICE,
         reasoning_effort: str | None = None,
         clock: Clock | None = None,
         *, anthropic_thinking_budgets=None) -> dict:
    """One non-streaming Responses API turn, OpenAI-shaped in and out.

    ``messages`` uses the OpenAI chat shape (system/user/assistant/tool
    roles); the translation happens here so callers are protocol-blind.
    ``tools`` are OpenAI function specs, flattened for the wire.
    ``max_tokens`` maps to ``max_output_tokens`` on the wire.
    Returns ``{"content": str, "tool_calls": [...] or None,
    "usage": {...}, "finish_reason": ... or None}`` — the same shape
    as ``shared.api_client.chat``, plus the dialect-native ``status``.
    ``reasoning_effort`` is an effort level from
    :data:`shared.reasoning.REASONING_EFFORTS`; when set, the request
    carries ``{"reasoning": {"effort": ...}}`` and the temperature
    field is omitted; ``None`` (unset) leaves both off the wire shape.
    ``clock`` drives the retry backoff sleep (``None`` — the production
    default — keeps ``RealClock``).
    ``anthropic_thinking_budgets`` is accepted-and-ignored: the router
    passes caller kwargs uniformly across dialects, and this dialect
    has no Anthropic-style budget concept.
    """
    # ``api_spec`` (pure internal-key stripping) is imported lazily so
    # the module imports cleanly even where ``tools/`` is unavailable.
    from tools.core.api_spec import api_spec

    if not model:
        # No model configured: resolve the endpoint's first model (once
        # per base_url, cached) so every caller gets the fallback.
        model = _resolve_cached_model(base_url, api_key, clock=clock)
    items, instructions = responses_translation.translate_messages(messages)
    payload: dict = {
        "model": model,
        "input": items,
        "max_output_tokens": max_tokens,
    }
    if instructions:
        payload["instructions"] = instructions
    specs = [api_spec(tool) for tool in tools or []]
    translated_tools = responses_translation.translate_tools(specs)
    if translated_tools:
        payload["tools"] = translated_tools
    if tool_choice:
        payload["tool_choice"] = tool_choice
    # Reasoning is sent only when an effort level is set; ``None``
    # (unset) leaves no reasoning field on the wire. The mapping module
    # owns the dialect translation and the temperature resolution
    # (the temperature field is omitted when reasoning is enabled).
    resolved_temperature = reasoning.resolve_temperature(
        temperature, reasoning_effort)
    # Temperature is sent only when supplied; a supplied 0 reaches the
    # wire verbatim (omission, not falsiness, is the rule).
    if resolved_temperature is not None:
        payload["temperature"] = resolved_temperature
    if reasoning_effort is not None:
        payload.update(reasoning.responses_reasoning_fields(reasoning_effort))

    response = _request(base_url, "/v1/responses", api_key, payload,
                        clock=clock)
    return _normalize_response(response)
