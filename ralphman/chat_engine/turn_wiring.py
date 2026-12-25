"""The chat turn's per-turn wiring closures (extraction from ``turn``).

The three closures the turn loop shares across its setup, its loop,
and the batch executor — message persistence, cancel-path
placeholder persistence, and the mid-turn queue injection — moved
here from :mod:`ralphman.chat_engine.turn` unchanged (a mechanical
split to keep that module under the file-size guardrail). ``turn``
re-exports every moved name so existing imports keep working.

The closures are bound once per turn (``make_turn_wiring`` returns the
three bound callables); behaviour is identical to their former
in-function definitions — every docstring and code path is the
original's.
"""

from __future__ import annotations

import logging

from .repair import INTERRUPTED_CALL_RESULT

logger = logging.getLogger("ralphman.chat_engine.turn")


def make_turn_wiring(store, chat_id: str, emit, *, drain_queued=None,
                     clear_stop_flag=None):
    """Bind one turn's wiring closures; return ``(add, persist_cancel,
    inject_queued)``.

    ``emit`` is the turn's lifecycle-event emitter; ``drain_queued``
    and ``clear_stop_flag`` are the mid-turn injection seams (both may
    be ``None``: nothing is injected and the stop flag is left alone).
    """

    def _add(role, content, **kwargs):
        """Persist one message and emit it as a ``message`` event
        (the payload wraps the stored message with its ``chatId``).
        """
        message = store.add_message(chat_id, role, content, **kwargs)
        emit("message", dict(message, chatId=chat_id))
        return message

    def _persist_cancellations(exc) -> None:
        """Persist interrupted tool results when a turn is stopped.

        The cancel context names the unanswered calls; each gets the
        placeholder via ``store.add_message`` — not ``_add``, so no
        extra ``message`` events go out (the cancel event already told
        subscribers the turn ended). Watch calls are never touched —
        they are the parking signal and never cancel.
        """
        interrupted = getattr(exc, "interrupted_ids", None) or []
        for call_id in interrupted:
            store.add_message(chat_id, "tool", INTERRUPTED_CALL_RESULT,
                              tool_call_id=call_id)
            logger.info(
                "chat %s: persisted interruption placeholder for tool "
                "call %s (turn cancelled mid-batch)", chat_id, call_id)

    def _inject_queued() -> int:
        """Deliver one batch of mid-turn queued messages. True if any.

        Runs ONLY at the well-formed points (loop top after the
        cancel check, after a complete tool batch): the queue is
        drained, the stop flag cleared once for the whole batch, and
        every record persisted as its own user message in insertion
        order. Each drained row also publishes ``queue_removed`` (its
        id) so the strip row the earlier ``queued`` event appended is
        dropped in place.
        """
        items = drain_queued() or []
        if not items:
            return False
        if clear_stop_flag is not None:
            clear_stop_flag()
        for item in items:
            _add("user", item.get("text"),
                 attachments=item.get("attachments"))
            emit("queue_removed", {"chatId": chat_id,
                                   "id": item.get("id")})
        return True

    return _add, _persist_cancellations, _inject_queued
