"""Provider-aware dispatch onto the shared chat clients.

The ``provider`` setting selects the API dialect every surface talks
to:

- ``"openai-compatible"`` routes to :mod:`shared.api_client`
  (the endpoint's ``/chat/completions``);
- ``"anthropic"`` routes to :mod:`shared.anthropic_client`
  (the Messages API);
- ``"openai-responses"`` routes to :mod:`shared.responses_client`
  (the Responses API, ``POST /v1/responses``).

All three clients implement the same :func:`chat` contract and return
the same normalised message shape, so call sites are provider-blind:
they pass the provider value through and never learn which dialect
answered.

The resolver is deliberately thin — no HTTP, no translation, no
retry logic of its own; it only picks the client. Every surface
resolves the API key from the same environment variable
(``RALPH_API_KEY``), so the fill helper
(:func:`shared.anthropic_client.api_key_from_env`) resolves identically
to the callers' lookup. The clients are referenced through their module
objects so tests that patch the clients' ``chat`` keep working.

Unknown or missing provider values fall back to the openai-compatible
client: the historical default must keep working even if a settings
file carries a stale or unrecognised value. The fallback is logged at
WARNING (each distinct bad value once per process, repeats at DEBUG)
so a stale settings file is diagnosable from the server log; the
fallback itself never changes dispatch behaviour.

Naming decision — ``finish_reason`` is the cross-dialect key: both
clients attach ``finish_reason`` to the returned message (the anthropic
client maps its native ``stop_reason`` onto it, keeping ``stop_reason``
as a dialect-native extra). Call sites that only read
``content``/``tool_calls`` are unaffected; cross-cutting consumers
(read this chokepoint's trace, post-mortem diagnosis) can rely on one
key regardless of provider.
"""

from __future__ import annotations

import logging

from . import (
    anthropic_client,
    api_client,
    inference_trace,
    message_wellformedness,
    responses_client,
)

#: Logger for well-formedness warnings: the chokepoint tripwire.
#: Never fires in healthy operation — see
#: :mod:`shared.message_wellformedness` for the self-heal decision.
#: Explicit name (not ``__name__``): the qualified module path
#: (``ralphman.shared.api_router``) would rename the logger away from
#: the ``shared.*`` logger-name convention every consumer and test
#: filters on.
logger = logging.getLogger("shared.api_router")

#: The provider value that selects the Anthropic Messages API.
ANTHROPIC = "anthropic"

#: The provider value (and fallback) for OpenAI-compatible endpoints.
OPENAI_COMPATIBLE = "openai-compatible"

#: The provider value for the OpenAI Responses API dialect.
OPENAI_RESPONSES = "openai-responses"

#: Provider values the router knows how to dispatch. Anything else
#: (including None/empty) falls back to the openai-compatible client.
KNOWN_PROVIDERS = frozenset({OPENAI_COMPATIBLE, ANTHROPIC, OPENAI_RESPONSES})

#: Distinct bad provider values already warned about this process. The
#: first occurrence of each distinct value logs at WARNING; repeats log
#: at DEBUG only, so a wedged surface cannot flood the log. A set is
#: enough — the bad-value space is tiny and bounded by settings files.
_warned_bad_providers: set[str] = set()


def chat(base_url: str, api_key: str, model: str, messages: list[dict],
         tools: list[dict] | None = None, provider: str | None = None,
         **kwargs) -> dict:
    """One non-streaming chat turn, dispatched by ``provider``.

    ``provider == "anthropic"`` routes to
    :func:`shared.anthropic_client.chat` (the API key is resolved via
    :func:`shared.anthropic_client.api_key_from_env` — the same
    ``RALPH_API_KEY`` lookup as every caller — when the caller's key
    is empty);
    ``provider == "openai-responses"`` routes to
    :func:`shared.responses_client.chat` (the caller's key is sent
    unchanged — the Responses engines in the wild may or may not
    require one); anything else routes to :func:`shared.api_client.chat`
    with the caller's key unchanged. ``tools`` defaults to ``None``:
    the openai-compatible client receives ``[]`` (its ``tools``
    parameter is required), the other two clients treat ``None`` as
    "no tools". All remaining keyword arguments (``max_tokens``, ``temperature``,
    ``tool_choice``, ``reasoning_effort``, ``anthropic_thinking_budgets``)
    pass through to the selected client unchanged. ``reasoning_effort``
    is an effort level from :data:`shared.reasoning.REASONING_EFFORTS`
    (or ``None`` — unset, no reasoning field on the wire); each client
    translates it via the shared mapping module.
    ``anthropic_thinking_budgets`` is the user-configured Anthropic
    budget map (see :func:`shared.reasoning.default_anthropic_budgets`);
    only the anthropic client accepts it, so call sites send it only
    when it differs from the module default (``None``).

    The result always carries ``finish_reason`` (see the module
    docstring for the naming decision), and — when
    :mod:`shared.inference_trace` is enabled — emits one skeleton
    record before the call and one summary record after it.

    Every message list is checked against the well-formedness
    contract (:func:`shared.message_wellformedness.validate_messages`)
    before dispatch. A malformed list is logged at WARNING (with a
    content-free skeleton) and dispatched anyway — the router never
    mutates a caller's list; see the validator's module docstring for
    the self-heal decision.
    """
    _warn_on_fallback(provider, model)
    violations = message_wellformedness.validate_messages(messages)
    if violations:
        logger.warning(
            "malformed message list (%d violation(s)): %s | skeleton=%s",
            len(violations), "; ".join(violations),
            message_wellformedness.message_skeleton(messages))
    trace = inference_trace.is_enabled()
    if (provider or "").strip() == ANTHROPIC:
        if trace:
            _log_skeleton(messages, tools, model, provider, ANTHROPIC)
        result = anthropic_client.chat(
            base_url, api_key or anthropic_client.api_key_from_env(),
            model, messages, tools=tools, **kwargs)
    elif (provider or "").strip() == OPENAI_RESPONSES:
        if trace:
            _log_skeleton(messages, tools, model, provider, OPENAI_RESPONSES)
        result = responses_client.chat(
            base_url, api_key, model, messages, tools=tools, **kwargs)
    else:
        if trace:
            _log_skeleton(messages, tools, model, provider,
                          OPENAI_COMPATIBLE)
        result = api_client.chat(
            base_url, api_key, model, messages, tools=tools or [], **kwargs)
    if trace:
        _log_summary(result, model)
    return result


def _warn_on_fallback(provider: str | None, model: str) -> None:
    """Log a WARNING when an unrecognised provider falls back to openai.

    The router's dispatch treats any provider other than
    ``anthropic``/``openai-responses`` as the openai-compatible client
    (including ``None``/empty for historical compatibility). That
    fallback is deliberate, but a stale settings value is a
    misconfiguration worth surfacing once: the first occurrence of each
    distinct bad value logs at WARNING (with the repr and the fallback
    target for identification); repeats log at DEBUG so a wedged surface
    cannot flood the log. Logging never changes dispatch behaviour.
    """
    if (provider or "").strip() in KNOWN_PROVIDERS:
        return
    message = (
        "unrecognised provider %r (model=%r); falling back to "
        "openai-compatible"
    )
    if provider in _warned_bad_providers:
        logger.debug(message, provider, model)
    else:
        _warned_bad_providers.add(provider)
        logger.warning(message, provider, model)


def _skeleton_entry(message: dict) -> dict:
    """One message's trace skeleton: identity and size, never content.

    Content is reduced to its character length (arrays to their part
    count) so the trace stays small and never leaks prompt text;
    tool-call ids/names are kept because an orphaned ``tool_calls``
    entry or a mismatched ``tool_call_id`` is exactly what the trace
    exists to expose.
    """
    role = message.get("role")
    entry: dict = {"role": role}
    content = message.get("content")
    if isinstance(content, str):
        entry["content_len"] = len(content)
    elif isinstance(content, list):
        entry["content_parts"] = len(content)
    else:
        entry["content_len"] = len(content) if content else 0
    tool_calls = message.get("tool_calls") or []
    if tool_calls:
        entry["tool_calls"] = [
            {"id": call.get("id"),
             "name": (call.get("function") or {}).get("name")}
            for call in tool_calls]
    if role == "tool":
        entry["tool_call_id"] = message.get("tool_call_id")
    return entry


def _log_skeleton(messages: list[dict], tools: list[dict] | None,
                  model: str, provider: str | None,
                  dialect: str) -> None:
    """Log the pre-call skeleton on the inference-trace logger."""
    inference_trace.logger.info(
        "call start: model=%s provider=%r dialect=%s tools=%d messages=%s",
        model, provider, dialect, len(tools or []),
        [_skeleton_entry(m) for m in messages])


def _log_summary(result: dict, model: str) -> None:
    """Log the post-call summary on the inference-trace logger."""
    inference_trace.logger.info(
        "call end: model=%s finish_reason=%s tool_calls=%d usage=%s",
        model, result.get("finish_reason"),
        len(result.get("tool_calls") or []), result.get("usage"))

