"""The chat turn's model loop (extraction from ``turn``).

The per-round loop the turn drives — cancel checks, mid-turn
injection boundaries, overflow pre-flight, the model call, usage
observation, tool-batch dispatch, length-retry, and completion —
moved here from :mod:`ralphman.chat_engine.turn` unchanged (a
mechanical split to keep that module under the file-size guardrail,
following the same extraction pattern as ``turn_wiring`` and
``tool_batch``). ``turn`` owns the setup (tool specs, guard, batch
executor, view-rebuild closures) and delegates one round-driver
call; behaviour is identical — every code path and docstring is the
original's.
"""

from __future__ import annotations

import logging

from .cancel import TurnCancelled
from .length_retry import (
    append_length_nudge,
    should_retry_truncation,
    warn_length_truncation,
)
from .overflow_guard import ContextOverflow
from .park import dangling_parkable_calls
from .tools_fn import (
    _emit_context_usage,
    _maybe_nudge_compact,
)
from .watch import _parked_events

from shared.prompts import chat_reflection_message

logger = logging.getLogger("ralphman.chat_engine.turn")


def run_turn_model_loop(*, chat_id, store, should_cancel, drain_queued,
                        add_message, persist_cancellations, inject_queued,
                        messages, history, state_box,
                        nudge_decision, overflow_guard, run_batch,
                        rebind_api_view, settings, max_tokens, chat_fn,
                        api_key, model, base_url, chat_tools, emit,
                        set_mode=None):
    """Drive one turn's model rounds; return the completion payload
    (``{"reply": ...}`` or ``{"reply": ..., "parked": True}``).

    Raises :class:`~chat_engine.cancel.TurnCancelled` on a cancel and
    :class:`~chat_engine.overflow_guard.ContextOverflow` on a provable
    context overflow — both propagate untouched to the caller.
    ``history`` is re-read from the store after each batch (exactly as
    the in-function loop did — the batch executor holds no shared
    history binding); ``compactions`` is
    re-attached from ``state_box`` after each batch, exactly as the
    in-function loop did. ``set_mode(mode)`` (optional) mirrors each
    ``turn_status`` phase into the caller's own state right next to
    the event (default None: events only).
    """
    reply = ""
    compactions = state_box["compactions"]
    # Token-cap truncation retries for this turn (bounded by
    # :data:`length_retry.LENGTH_RETRY_MAX`; see that module).
    length_retries = 0
    # No round limit: the loop runs until the model replies without tool
    # calls. Repeated identical calls are handled by the duplicate ladder
    # (warn -> block -> reflect -> stop at the configured threshold).
    while True:
        if should_cancel():
            # Loop-top cancel: no batch was announced for THIS round;
            # danglers belong to an earlier turn (turn-start orphan
            # guard).
            emit("turn_cancelled", {"chatId": chat_id})
            raise TurnCancelled("Turn cancelled.")
        # Mid-turn injection boundary: queued messages picked up at the
        # loop top land BEFORE the model call; a history with dangling
        # parkable calls is parked (the turn defers, like end-of-turn
        # dispatch) and the messages stay queued for the resume turn.
        if drain_queued is not None and not dangling_parkable_calls(history):
            if inject_queued():
                rebind_api_view()
        # Pre-flight (see :mod:`chat_engine.overflow_guard`): never send
        # a request that provably crosses the hard budget cliff
        # (``contextWindow - max_tokens``); over budget the turn fails
        # legibly (the error surfaces as the ``turn_error`` event; the
        # stored transcript is untouched) and no model call is made.
        try:
            overflow_guard.preflight(
                context_window=settings.get("contextWindow"),
                max_tokens=max_tokens)
        except ContextOverflow:
            logger.warning(
                "chat %s: pre-flight context overflow — stopping the "
                "turn without sending the request", chat_id)
            raise
        # The advisory compact nudge (:func:`tools_fn._maybe_nudge_compact`):
        # the model decides; budget input is this turn's ``max_tokens`` cap.
        _maybe_nudge_compact(messages, history, compactions, nudge_decision,
                             settings, emit, chat_id, max_tokens=max_tokens)
        chat_kwargs = {}
        if max_tokens is not None:
            chat_kwargs["max_tokens"] = max_tokens
        # The placeholder's "thinking" phase event (the two-mode
        # in-flight contract is documented on ``run_chat_turn``), just
        # before every model call. The mode is mirrored into the
        # caller's state (the turn manager in production) so a chat
        # opened mid-call reads it from the record.
        emit("turn_status", {"chatId": chat_id, "mode": "thinking"})
        if set_mode is not None:
            set_mode("thinking")
        # The model call with the reactive catch: a mis-estimated
        # request the provider still rejects as context-exceeded 400
        # becomes the same legible failure; every other error
        # propagates untouched.
        message = overflow_guard.call(
            chat_fn, base_url, api_key, model, messages,
            tools=chat_tools, **chat_kwargs)
        content = (message.get("content") or "").strip()
        tool_calls = message.get("tool_calls") or []
        # Token usage, when carried: persisted on the assistant message
        # (None stores nothing), published over the bus for the UI meter
        # (never zeros when unknown), and remembered for the next nudge
        # check — from fresh usage, so after a mid-turn compaction the
        # meter recovers.
        usage = message.get("usage") or None
        nudge_decision.observe(usage)
        _emit_context_usage(emit, chat_id, usage, settings)
        if tool_calls:
            # A length-truncated reply whose tool calls came through is
            # valid: warn but proceed (no retry — see the length branch
            # below, which owns text-only truncation).
            if message.get("finish_reason") == "length":
                warn_length_truncation(message, chat_id, max_tokens)
            messages.append({
                "role": "assistant",
                "content": content or None,
                "tool_calls": tool_calls,
            })
            add_message("assistant", content, tool_calls=tool_calls,
                        usage=usage)
            # The batch executor (extracted module) runs the whole
            # batch; ``state_box`` carries the compaction list the
            # executor may have refreshed mid-batch.
            try:
                outcome = run_batch(tool_calls)
            except TurnCancelled as exc:
                # Cancel-path persistence: every announced call the
                # batch never answered gets a durable interruption
                # placeholder before the exception leaves the turn.
                persist_cancellations(exc)
                raise
            # The executor may have refreshed the compaction cell
            # mid-batch (a compact call); carry it into the nudge check
            # and any API-view rebuild. The history is re-read here too
            # (the post-batch injection boundary and the parked-event
            # payload see the tool results just persisted).
            compactions = state_box["compactions"]
            history = store.list_messages(chat_id)
            if outcome.get("stopped"):
                # The ladder hit the chat stop threshold: end the turn
                # with an explanatory message instead of looping.
                emit("turn_completed", {"chatId": chat_id})
                return {"reply": outcome["reply"]}
            if outcome.get("parked"):
                # Parking: end the turn; the delivery resumes the chat
                # when the wait ends. The parked events let the client
                # show the waiting banner without a refetch — a missed
                # event is a DELIBERATELY accepted gap (the banner
                # returns on the next open / reconnect refetch). A
                # failed publish must never break the turn.
                for event_name, payload in _parked_events(chat_id, history):
                    try:
                        emit(event_name, payload)
                    except Exception:  # noqa: BLE001 - a hint is not the turn
                        logger.debug(
                            "%s publish failed for chat %s",
                            event_name, chat_id, exc_info=True)
                emit("turn_completed", {"chatId": chat_id})
                return {"reply": "", "parked": True}
            # The second mid-turn injection boundary: the only
            # well-formed moment after an assistant message with tool
            # calls; skipped for a parked turn, same as the loop-top.
            if (drain_queued is not None
                    and not dangling_parkable_calls(history)):
                if inject_queued():
                    rebind_api_view()
            reflection = outcome.get("reflection")
            if reflection:
                reflection_text = chat_reflection_message(
                    reflection[0], target=reflection[1])
                messages.append({"role": "user", "content": reflection_text})
                add_message("user", reflection_text)
            continue
        # Token-cap truncation (``finish_reason == "length"``, see
        # :mod:`length_retry`), text-only: warn naming the cap, then
        # nudge to re-emit concisely or split via tool calls — bounded
        # by LENGTH_RETRY_MAX; past the cap the truncated reply ends
        # the turn as-is.
        if message.get("finish_reason") == "length":
            warn_length_truncation(message, chat_id, max_tokens)
            if should_retry_truncation(message, length_retries):
                length_retries += 1
                append_length_nudge(messages, add_message, content, usage)
                continue
        reply = content
        break

    add_message("assistant", reply, usage=usage)
    emit("turn_completed", {"chatId": chat_id})
    return {"reply": reply}




