#!/usr/bin/env python3
"""One-shot "explain command" inference for a ``run_command`` call.

Two routes share the one-shot helper here. The chat-scoped route
resolves the assistant ``tool_calls`` entry with the given
``tool_call_id`` (must be a ``run_command`` call) plus its tool result
message from the chat transcript; the generic route
(``POST /api/explain-command``) accepts the literal
``{"command": ..., "result": ...}`` pair straight from the request
body (the loop log surfaces carry the command and result in the event
payload — there is no chat id to resolve). Both run ONE model call (no
tools) that explains what the command and its output mean, and return
the text. Synchronous request/response only: no durable queue, no
consumer, no transcript write, no SSE event — the explanation is
disposable.

Model-call conventions mirror
:func:`chat_support.chat_classifier.classify_chat`: provider-aware
dispatch through ``shared.api_router.chat``, the standard API-key
lookup, and a module-level ``_test_chat_fn`` seam that takes precedence
over the real client so tests never touch the network.

The model call is slow (seconds). Like the other chat POSTs that call
the model, it runs directly on the request thread — a v1 decision; the
turn engine's asynchronous dispatch is deliberately not reused.
"""

from __future__ import annotations

import json
import logging

#: The tool call the explain endpoint resolves. Any other function name
#: for the given ``tool_call_id`` is a 400 (the endpoint explains shell
#: commands, nothing else).
COMMAND_TOOL_NAME = "run_command"

#: The tool output is truncated to this many characters before it joins
#: the prompt — the explanation is a breakdown, not a report, and a huge
#: command log must not blow up the one-shot input.
MAX_OUTPUT_CHARS = 4000

#: Response token cap for the one-shot explanation. The cap must
#: comfortably fit the prompt's own contract — a bullet breakdown plus
#: an optional short summary — with headroom for real explanations
#: (which were observed truncating at the old 300-token cap), while
#: still bounding a misbehaving model. Bullets are token-cheaper than
#: flowing prose, so 600 still fits the new contract without raising.
EXPLAIN_MAX_TOKENS = 600

logger = logging.getLogger("ralphman.chat-api")

EXPLAIN_COMMAND_PROMPT = (
    "Explain this shell command in two parts. "
    "1. Breakdown: one short bullet point per distinct part, flag, or "
    "segment of the command, each saying concretely what that piece "
    "does. "
    "2. Summary (optional): 1-3 plain sentences (no heading) noting "
    "anything notable about the result — errors or unusual details. "
    "Omit the summary entirely when the output is unremarkable. "
    "Do not repeat the output verbatim."
)

#: Test-only seam (mirrors ``chat_classifier._test_chat_fn``): when set,
#: a callable, :func:`explain_command` uses it instead of the real
#: provider client. Production never sets it; tests use it to fake the
#: model call without touching the network.
_test_chat_fn = None


class CommandExplanationError(Exception):
    """The provider call failed; ``status_code`` maps it at the route.

    Always constructed with the error's own message so the route can
    surface the model's error text to the client (the provider
    exception is already logged with a traceback before the raise).
    """

    def __init__(self, message: str, status_code: int = 502):
        super().__init__(message)
        self.status_code = status_code


def resolve_command_call(messages: list[dict], tool_call_id: str) -> tuple[str, str | None]:
    """Return ``(command, output)`` for one ``run_command`` tool call.

    Finds the assistant message whose ``tool_calls`` list carries the
    given ``tool_call_id`` with ``function.name == "run_command"`` and
    extracts the command from its JSON ``function.arguments``. Then
    finds the tool result message with the same ``tool_call_id`` for
    the output text.

    Raises :class:`ValueError` (route maps to 400) when no such call
    exists or the call is a different tool. A missing or empty tool
    result is NOT an error: the output comes back as ``None`` and the
    explanation covers the command alone.
    """
    command = None
    for message in messages:
        if message.get("role") != "assistant":
            continue
        for call in message.get("tool_calls") or []:
            if not isinstance(call, dict):
                continue
            if call.get("id") != tool_call_id:
                continue
            function = call.get("function") or {}
            if function.get("name") != COMMAND_TOOL_NAME:
                raise ValueError(
                    "Tool call %s is a %r call, not a %r call." % (
                        tool_call_id, function.get("name"),
                        COMMAND_TOOL_NAME))
            try:
                arguments = json.loads(function.get("arguments") or "{}")
            except ValueError:
                raise ValueError(
                    "Tool call %s carries unparseable arguments."
                    % tool_call_id) from None
            if not isinstance(arguments, dict):
                raise ValueError(
                    "Tool call %s arguments must be an object."
                    % tool_call_id)
            command = arguments.get("command")
            break
        if command is not None:
            break
    if command is None:
        raise ValueError("No %r tool call with id %s in this chat." % (
            COMMAND_TOOL_NAME, tool_call_id))
    if not isinstance(command, str) or not command.strip():
        raise ValueError("Tool call %s carries an empty command."
                         % tool_call_id)
    output = None
    for message in messages:
        if message.get("role") != "tool":
            continue
        if message.get("tool_call_id") != tool_call_id:
            continue
        text = (message.get("content") or "").strip()
        if text:
            output = text
            break
    return command, output


def build_explain_messages(command: str, output: str | None) -> list[dict]:
    """Build the one-shot explanation message list.

    The command is passed as-is; the tool output is truncated to
    :data:`MAX_OUTPUT_CHARS` characters (a marker line says so when it
    bites) and replaced by an availability note when missing. Exit
    context rides inside the output text as-is — no structure is
    parsed out of it.
    """
    if output is None:
        result_block = ("Command output: unavailable (the tool result is "
                        "missing or empty; say so in the explanation).")
    else:
        if len(output) > MAX_OUTPUT_CHARS:
            output = output[:MAX_OUTPUT_CHARS] + "\n[truncated]"
        result_block = "Command output:\n" + output
    prompt = "%s\n\nCommand:\n%s\n\n%s" % (
        EXPLAIN_COMMAND_PROMPT, command, result_block)
    return [{"role": "user", "content": prompt}]


def _run_explain_one_shot(command: str, output: str | None,
                          context: str, chat_fn=None) -> dict:
    """Run the one-shot provider call and return ``{"explanation": ...}``.

    Shared by both explain routes: builds the prompt via
    :func:`build_explain_messages`, dispatches through the provider
    (the ``_test_chat_fn`` seam keeps precedence), and maps failures to
    :class:`CommandExplanationError`. ``context`` names the caller in
    the failure logs (chat + tool call id, or the generic route's
    request identity).
    """
    prompt_messages = build_explain_messages(command, output)

    import ralphman.chat_engine as chat_engine
    from functools import partial

    from ralphman.shared import api_router
    from ralphman.shared.reasoning import default_anthropic_budgets
    import ralphman.chat_api as chat_api

    settings = chat_api.get_settings()
    if chat_fn is None:
        # Provider-aware dispatch; the test seam keeps precedence
        # (same convention as the auto-classifier). No thinking level:
        # a one-shot explanation needs the provider/baseUrl/model
        # settings only.
        chat_fn = _test_chat_fn or partial(
            api_router.chat, provider=settings.get("provider"),
            anthropic_thinking_budgets=default_anthropic_budgets(
                settings))
    api_key = chat_engine.api_key_from_env()
    base_url = str(settings.get("baseUrl", "")).rstrip("/")
    model = str(settings.get("model") or "")

    try:
        result = chat_fn(base_url, api_key, model, prompt_messages,
                         tools=[], max_tokens=EXPLAIN_MAX_TOKENS)
    except Exception as exc:  # noqa: BLE001 - surfaced to the client
        # Logging discipline: the full traceback (with the identifying
        # context) reaches the log, and the client gets the provider's
        # error message through the 502.
        logger.error(
            "explain-command failed (%s)", context, exc_info=True)
        raise CommandExplanationError(
            str(exc) or "The model call failed.") from exc
    explanation = (result.get("content") or "").strip()
    if not explanation:
        # An empty reply is a provider failure, not a silent success:
        # log it and surface the same 502 as a call exception.
        logger.warning(
            "explain-command (%s): model returned an empty explanation",
            context)
        raise CommandExplanationError(
            "The model returned an empty explanation.")
    return {"explanation": explanation}


def explain_command(chat_id: str, tool_call_id: str,
                    chat_fn=None) -> dict:
    """Run the one-shot explanation for a ``run_command`` call.

    Returns ``{"explanation": "<text>"}``. Raises
    :class:`~chats.ChatNotFoundError` for an unknown chat (route ->
    404) and :class:`CommandExplanationError` for a validation
    (400) or provider (502) failure; the route maps the status.
    """
    import ralphman.paths as paths

    store = paths.get_chat_store()
    # Validate the chat exists first; a deleted chat 404s even when
    # the tool call id is equally unknown.
    store.get_chat(chat_id)
    messages = store.list_messages(chat_id)
    command, output = resolve_command_call(messages, tool_call_id)
    return _run_explain_one_shot(
        command, output,
        "chat %s tool call %s" % (chat_id, tool_call_id),
        chat_fn=chat_fn)


def explain_command_generic(body: dict, chat_fn=None) -> dict:
    """One-shot explanation for a literal ``{"command", "result"}`` body.

    The generic route's shape (``POST /api/explain-command``): the
    caller carries the command and (optionally) its result text in the
    request body — the loop log surfaces have no chat id and no tool
    call id to resolve. Missing or empty ``command`` raises
    :class:`ValueError` (route -> 400); provider failure raises
    :class:`CommandExplanationError` (502), same conventions as the
    chat-scoped route.
    """
    if not isinstance(body, dict):
        raise ValueError("Body must be a JSON object.")
    command = body.get("command")
    if not isinstance(command, str) or not command.strip():
        raise ValueError("command must be a non-empty string.")
    result = body.get("result")
    if result is not None and not isinstance(result, str):
        raise ValueError("result must be a string when present.")
    output = result.strip() if result else None
    return _run_explain_one_shot(
        command.strip(), output, "generic request", chat_fn=chat_fn)
