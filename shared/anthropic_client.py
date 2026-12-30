"""Anthropic Messages API access: request translation, chat, response
normalisation.

This module speaks the Anthropic Messages API (``POST /v1/messages``)
and implements the same :func:`chat` contract as :mod:`shared.api_client`
so call sites are protocol-blind: they pass OpenAI-shaped messages
(``system``/``user``/``assistant``/``tool`` roles, string or array
content, ``tool_calls``) and receive the same normalised dict shape
(``{"content": str, "tool_calls": [...] or None, "usage": {...},
"finish_reason": ... or None}``).

Translation in (OpenAI shape -> Messages API):

- ``system`` messages are extracted into the top-level ``system`` field
  (the Messages API has no ``system`` message role).
- ``assistant`` ``tool_calls`` become ``tool_use`` content blocks.
- ``tool``-role messages become ``user`` messages containing
  ``tool_result`` blocks keyed by ``tool_use_id``. Image-bearing
  results — in either the ``attachments`` shape or an OpenAI-style
  content array with ``image_url`` parts — become block-array
  ``tool_result`` content (a ``text`` block plus base64 ``image``
  blocks); text-only results stay plain strings.
- ``image_url`` content parts (``data:<mime>;base64,<data>`` URLs)
  become Anthropic base64 ``image`` blocks.

Translation out (Messages API response -> OpenAI shape):

- ``text`` content blocks concatenate into ``content``.
- ``tool_use`` blocks become OpenAI-shaped ``tool_calls`` entries
  (``{"id", "type": "function", "function": {"name", "arguments"}}``
  with ``arguments`` as a JSON string, matching what the engines'
  ``normalize_tool_calls`` consumes).
- ``usage`` is mapped to the OpenAI token-count keys
  (``prompt_tokens``/``completion_tokens``/``total_tokens``);
  ``prompt_tokens`` sums ``input_tokens`` plus the cache fields
  (``cache_read_input_tokens``/``cache_creation_input_tokens``), and
  the cached-read count is also exposed as
  ``prompt_tokens_details.cached_tokens``.

The file is deliberately self-contained: it reuses the retry/backoff
posture of :mod:`shared.api_client` (429/5xx and network-error retries
with exponential backoff) but shares no HTTP helper code.
"""

from __future__ import annotations

import json
import os
import socket
import time
from threading import Lock
import urllib.error
import urllib.request

from shared import reasoning
from shared.clock import Clock, RealClock
from shared.model_cache import ModelCache

#: Current stable Anthropic API version header value.
ANTHROPIC_VERSION = "2023-06-01"

#: Response token cap, matching ``shared.api_client.DEFAULT_MAX_TOKENS``.
#: ``max_tokens`` is required by the Messages API, so it always has a
#: default here.
DEFAULT_MAX_TOKENS = 16384

#: HTTP status codes retried with exponential backoff, matching
#: ``shared.api_client``'s posture.
_RETRYABLE_CODES = (429, 500, 502, 503, 504)

#: Maximum number of attempts per request (1 initial + 3 retries).
_MAX_ATTEMPTS = 4


class ModelResolutionError(RuntimeError):
    """Raised when no model can be resolved for a request.

    Mirrors :class:`shared.api_client.ModelResolutionError`: a proper
    exception (not ``SystemExit``) so callers can catch and report it.
    """


def api_key_from_env() -> str:
    """Resolve the API key from the environment.

    ``RALPH_API_KEY`` is the standardized key variable for all
    providers (kept for symmetry with the other clients, so
    :mod:`shared.api_router` can fill the anthropic path through the
    same lookup as every caller). Empty string when unset.
    """
    return os.environ.get("RALPH_API_KEY", "")



def _request(base_url: str, path: str, api_key: str,
             payload: dict | None = None, timeout: float = 600,
             clock: Clock | None = None) -> dict:
    """Request ``{base_url}{path}`` with retries.

    ``payload`` is JSON-POSTed; ``None`` issues a GET. Retries 429/5xx
    responses and network errors with exponential backoff (1s, 2s, 4s),
    mirroring ``shared.api_client.api_request``. Raises ``RuntimeError``
    when the attempts are exhausted or the failure is not retryable.
    ``clock`` drives the backoff sleep (``None`` — the production
    default — keeps ``RealClock``, byte-identical to direct
    ``time.sleep``); tests may inject a fake.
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
                "x-api-key": api_key or "",
                "anthropic-version": ANTHROPIC_VERSION,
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


def _image_block_from_url(url: str) -> dict | None:
    """Translate an OpenAI ``image_url`` part into an Anthropic image
    block. Only ``data:<mime>;base64,<data>`` URLs are supported (the
    shape the chat engine produces); anything else returns ``None`` so
    the caller can skip it.
    """
    if not isinstance(url, str) or not url.startswith("data:"):
        return None
    header, _, data = url[len("data:"):].partition(";base64,")
    if not data:
        return None
    media_type = header or "image/png"
    return {"type": "image",
            "source": {"type": "base64",
                       "media_type": media_type,
                       "data": data}}


def _content_to_blocks(content) -> list[dict]:
    """Normalise OpenAI message content into Anthropic content blocks.

    String content becomes a single ``text`` block. Array content
    passes ``text`` parts through and translates ``image_url`` parts
    into base64 ``image`` blocks (unsupported parts are skipped).
    """
    if isinstance(content, str):
        return [{"type": "text", "text": content}] if content else []
    blocks: list[dict] = []
    for part in content or []:
        if not isinstance(part, dict):
            continue
        part_type = part.get("type")
        if part_type == "text":
            text = part.get("text") or ""
            if text:
                blocks.append({"type": "text", "text": text})
        elif part_type == "image_url":
            image_url = part.get("image_url") or {}
            block = _image_block_from_url(image_url.get("url", ""))
            if block is not None:
                blocks.append(block)
    return blocks


def _tool_result_content(message: dict):
    """The ``tool_result`` content for one ``tool``-role message.

    A plain string result with no images stays a string. Images arrive
    in two shapes (the engines produce both): the ``attachments`` list
    (``{"name", "mime", "data"}`` dicts with ``data`` base64 — the
    in-turn tool message) and an OpenAI-style content array carrying
    ``image_url`` parts (the chat resume view rebuilds every message
    from its stored form). Either way the content becomes the block-
    array form the Messages API supports for image-bearing results: a
    ``text`` block for the result text (omitted when empty) plus one
    base64 ``image`` block per image. Unsupported entries (missing data
    or mime) are skipped.
    """
    content = message.get("content") or ""
    attachments = message.get("attachments") or []
    if isinstance(content, list):
        blocks = _content_to_blocks(content)
        if not attachments and all(b["type"] == "text" for b in blocks):
            # A text-only array: unchanged from the pre-images path.
            return content
        text = "".join(b["text"] for b in blocks if b["type"] == "text")
        blocks = [b for b in blocks if b["type"] == "image"]
        if text:
            blocks.insert(0, {"type": "text", "text": text})
    elif attachments:
        blocks = [{"type": "text", "text": content}] if content else []
    else:
        return content
    for attachment in attachments:
        data = attachment.get("data") or ""
        media_type = attachment.get("mime") or "image/png"
        if not data:
            continue
        blocks.append({"type": "image",
                       "source": {"type": "base64",
                                  "media_type": media_type,
                                  "data": data}})
    if len(blocks) == 1 and blocks[0]["type"] == "text":
        # Every image was skipped: the text block alone keeps the
        # simple string form.
        return blocks[0]["text"]
    return blocks


def _translate_messages(messages: list[dict]) -> tuple[list[dict], list]:
    """Translate OpenAI-shaped messages into Messages API turns.

    Returns ``(turns, system)`` where ``system`` is the list of system
    texts (empty when no system message is present). System messages
    are extracted; assistant ``tool_calls`` become ``tool_use`` blocks;
    ``tool``-role messages become ``user`` turns with ``tool_result``
    blocks keyed by ``tool_use_id``.
    """
    system: list = []
    turns: list[dict] = []
    for message in messages:
        role = message.get("role")
        if role == "system":
            text = message.get("content")
            if isinstance(text, str) and text:
                system.append(text)
            elif isinstance(text, list):
                for block in _content_to_blocks(text):
                    if block["type"] == "text":
                        system.append(block["text"])
            continue
        if role == "assistant":
            blocks = _content_to_blocks(message.get("content"))
            for call in message.get("tool_calls") or []:
                function = call.get("function") or {}
                arguments = function.get("arguments", "{}")
                if not isinstance(arguments, str):
                    arguments = json.dumps(arguments)
                try:
                    input_obj = json.loads(arguments) if arguments else {}
                except (ValueError, TypeError):
                    input_obj = {}
                blocks.append({
                    "type": "tool_use",
                    "id": call.get("id") or "",
                    "name": function.get("name", ""),
                    "input": input_obj,
                })
            if blocks:
                turns.append({"role": "assistant", "content": blocks})
            continue
        if role == "tool":
            result_block = {
                "type": "tool_result",
                "tool_use_id": message.get("tool_call_id") or "",
                "content": _tool_result_content(message),
            }
            # Consecutive tool results merge into one user turn (the
            # Messages API expects tool_result blocks in a user message).
            if turns and turns[-1]["role"] == "user" and all(
                    isinstance(b, dict) and b.get("type") == "tool_result"
                    for b in turns[-1]["content"]):
                turns[-1]["content"].append(result_block)
            else:
                turns.append({"role": "user",
                              "content": [result_block]})
            continue
        # user (and anything else): a plain user turn.
        blocks = _content_to_blocks(message.get("content"))
        if blocks:
            turns.append({"role": "user", "content": blocks})

    return turns, system


def _translate_tools(tools: list[dict] | None) -> list[dict]:
    """Translate OpenAI function tool specs into Anthropic tool defs.

    Anthropic tools are flat: ``{"name", "description", "input_schema"}``
    (the OpenAI ``parameters`` schema becomes ``input_schema``).
    """
    translated = []
    for tool in tools or []:
        function = tool.get("function") or tool
        entry = {"name": function.get("name", "")}
        if function.get("description"):
            entry["description"] = function["description"]
        entry["input_schema"] = function.get("parameters") or {
            "type": "object", "properties": {}}
        translated.append(entry)
    return translated


def _normalize_response(response: dict) -> dict:
    """Normalise a Messages API response into the OpenAI message shape.

    ``text`` blocks concatenate into ``content``; ``tool_use`` blocks
    become OpenAI-shaped ``tool_calls`` (arguments as a JSON string);
    ``usage`` is mapped to the OpenAI token-count keys. The result has
    the same shape ``shared.api_client.chat`` returns, so call sites
    are protocol-blind.
    """
    content_parts: list[str] = []
    tool_calls: list[dict] = []
    for block in response.get("content") or []:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "text":
            content_parts.append(block.get("text") or "")
        elif block.get("type") == "tool_use":
            tool_calls.append({
                "id": block.get("id") or "",
                "type": "function",
                "function": {
                    "name": block.get("name", ""),
                    "arguments": json.dumps(block.get("input") or {}),
                },
            })

    usage = response.get("usage") or None
    if usage is not None:
        input_tokens = usage.get("input_tokens") or 0
        cache_read = usage.get("cache_read_input_tokens") or 0
        cache_creation = usage.get("cache_creation_input_tokens") or 0
        prompt_tokens = input_tokens + cache_read + cache_creation
        usage = {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": usage.get("output_tokens"),
            "total_tokens": prompt_tokens
            + (usage.get("output_tokens") or 0),
            "prompt_tokens_details": {"cached_tokens": cache_read},
        }

    return {
        "role": "assistant",
        "content": "".join(content_parts),
        "tool_calls": tool_calls or None,
        "usage": usage,
        "stop_reason": response.get("stop_reason"),
        # ``finish_reason`` is the cross-dialect key the shared
        # chokepoint contract guarantees; ``stop_reason`` stays as the
        # dialect-native spelling. Both carry the same value.
        "finish_reason": response.get("stop_reason"),
    }


def chat(base_url: str, api_key: str, model: str, messages: list[dict],
         tools: list[dict] | None = None,
         max_tokens: int = DEFAULT_MAX_TOKENS,
         temperature: float | None = None,
         tool_choice: str = "auto",
         reasoning_effort: str | None = None,
         clock: Clock | None = None,
         *, anthropic_thinking_budgets: dict | None = None) -> dict:
    """One non-streaming Messages API turn, OpenAI-shaped in and out.

    ``messages`` uses the OpenAI chat shape (system/user/assistant/tool
    roles); the translation happens here so callers are protocol-blind.
    ``tools`` are OpenAI function specs. ``max_tokens`` is required by
    the Messages API and defaults to :data:`DEFAULT_MAX_TOKENS`.
    Returns ``{"content": str, "tool_calls": [...] or None,
    "usage": {...}, "finish_reason": ... or None}`` — the same shape as
    ``shared.api_client.chat`` (``finish_reason`` carries the same
    value as the dialect-native ``stop_reason``).
    ``reasoning_effort`` is an effort level from
    :data:`shared.reasoning.REASONING_EFFORTS`; when set, the request
    carries the ``thinking`` block (budget must stay below
    ``max_tokens``) and the temperature field is omitted; ``None``
    (unset) leaves both off today's wire shape.
    ``clock`` drives the retry backoff sleep (``None`` — the production
    default — keeps ``RealClock``).
    ``anthropic_thinking_budgets`` is the user-configured budget map
    (per-effort ``budget_tokens``, see
    :func:`shared.reasoning.default_anthropic_budgets`); ``None`` (the
    production default when no override exists) falls back to
    :data:`shared.reasoning.ANTHROPIC_BUDGETS`.
    """
    if not model:
        # No model configured: resolve the endpoint's first model (once
        # per base_url, cached) so every caller gets the fallback.
        model = _resolve_cached_model(base_url, api_key, clock=clock)
    turns, system = _translate_messages(messages)
    payload: dict = {
        "model": model,
        "max_tokens": max_tokens,
        "messages": turns,
    }
    if system:
        payload["system"] = "\n\n".join(system)
    translated_tools = _translate_tools(tools)
    if translated_tools:
        payload["tools"] = translated_tools
        if tool_choice:
            payload["tool_choice"] = {"type": tool_choice}
    # Reasoning is sent only when an effort level is set; ``None``
    # (unset) leaves no thinking field on the wire. The mapping module
    # owns the budget resolution (the caller-injected overrides, or the
    # module defaults), the budget<max_tokens constraint (a violation
    # raises ValueError), and the temperature resolution (the
    # temperature field is omitted when reasoning is enabled —
    # Anthropic's extended thinking requires temperature 1).
    resolved_temperature = reasoning.resolve_temperature(
        temperature, reasoning_effort)
    # Temperature is sent only when supplied; a supplied 0 reaches the
    # wire verbatim (omission, not falsiness, is the rule).
    if resolved_temperature is not None:
        payload["temperature"] = resolved_temperature
    if reasoning_effort is not None:
        payload.update(reasoning.anthropic_reasoning_fields(
            reasoning_effort, max_tokens,
            budgets=anthropic_thinking_budgets))

    response = _request(base_url, "/messages", api_key, payload,
                        clock=clock)
    return _normalize_response(response)


def resolve_model(base_url: str, api_key: str, requested: str,
                  clock: Clock | None = None) -> str:
    """Resolve the model to use, querying the models-list API if needed.

    ``requested`` wins when non-empty. Otherwise the first model from
    Anthropic's models-list endpoint (``GET /v1/models``) is used. The
    response shape differs from OpenAI's ``/models``: it is
    ``{"data": [{"id", "display_name", "created_at", ...}],
    "has_more": bool, "first_id": ..., "last_id": ...}`` — a flat list
    of model objects under ``data`` (no OpenAI-style nesting).
    Raises :class:`ModelResolutionError` when no models are available.
    ``clock`` drives the retry backoff sleep (``None`` keeps
    ``RealClock``).
    """
    if requested:
        return requested
    response = _request(base_url, "/models", api_key, clock=clock)
    models = response.get("data") or []
    if not models:
        raise ModelResolutionError(
            f"no models available at {base_url.rstrip('/')}; "
            "configure a model in settings or pass --model")
    return str(models[0]["id"])


#: Cache of resolved default models, keyed by normalised ``base_url``.
#: The cache/dict/lock and the cached-resolve semantics come from the
#: shared :mod:`shared.model_cache` wrapper; this module owns its OWN
#: cache (its ``resolve_model`` resolves the Anthropic models-list
#: endpoint), and :func:`clear_model_cache` clears only it — other
#: clients' caches are unaffected. Without the cache every call would
#: pay an extra ``/models`` round-trip. Call :func:`clear_model_cache`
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

