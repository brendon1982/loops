"""The chat turn's context-overflow guard: pre-flight + reactive catch.

Extracted from :mod:`ralphman.chat_engine.turn` so the turn module stays
under the file-size guardrail. The guard is the per-turn wiring the turn
loop drives around each model call; the detection arithmetic lives in
:mod:`shared.context_overflow` and the conservative 400 classifier in
:mod:`shared.context_pressure`.

The engine never sends a request that provably exceeds the context
window: :meth:`TurnOverflowGuard.preflight` compares the estimate (the
last observed prompt plus the content appended since that observation)
against the hard budget cliff (``contextWindow - max_tokens``) and
raises the legible :class:`ContextOverflow` failure when the request
cannot fit. The turn worker surfaces that failure as the ``turn_error``
event; the stored transcript is untouched (the UI contract: the user
sees the full transcript). No automatic recovery — the user's manual
lever is branching from an earlier point.

The reactive catch (:meth:`TurnOverflowGuard.call`) is the backstop for
a mis-estimated request the provider still rejects: a context-exceeded
400 becomes the same legible failure; every other error propagates
untouched.
"""

from __future__ import annotations

import logging

from ralphman.shared.context_overflow import (
    CONTEXT_EXCEEDED_FAILURE_TEXT,
    over_budget,
)
from ralphman.shared.context_pressure import (
    NudgeDecision,
    is_context_exceeded,
    prompt_tokens,
)

logger = logging.getLogger("ralphman.chat_engine.turn")


class ContextOverflow(Exception):
    """The turn's legible context-window failure.

    Raised in place of sending a request that provably cannot fit the
    window (pre-flight), or in place of a raw provider context-exceeded
    400 (reactive). The message is the user-facing
    :data:`~shared.context_overflow.CONTEXT_EXCEEDED_FAILURE_TEXT`.
    """


class TurnOverflowGuard:
    """Per-turn context-overflow bookkeeping around the model call.

    Wraps the turn's :class:`~shared.context_pressure.NudgeDecision`
    (which observes usage and tracks the anchor — the guard never
    duplicates that state machine) plus one marker: the API-view length
    at the last usable usage observation. The estimate is the anchor
    plus the content appended since the marker; between observations
    the view only grows (a view rewrite means a successful compaction,
    which dropped the anchor — the estimate is undefined until the next
    call re-observes), so the marker-plus-anchor math alone is correct.
    """

    def __init__(self, nudge_decision: NudgeDecision, messages: list):
        self.nudge = nudge_decision
        self.messages = messages
        self.observed_len = len(messages)

    def observe(self) -> None:
        """Move the marker to the current view (a usable observation)."""
        self.observed_len = len(self.messages)

    def preflight(self, *, context_window, max_tokens) -> None:
        """Refuse a provably over-budget request (see the module doc).

        Skipped without a usable anchor (no observation yet, or an
        unusable ``context_window`` setting): the reactive catch covers
        the call in that case.
        """
        if over_budget(self.nudge.last_prompt_tokens, self.messages,
                       self.observed_len, context_window, max_tokens):
            raise ContextOverflow(CONTEXT_EXCEEDED_FAILURE_TEXT)

    def call(self, chat_fn, *args, **kwargs) -> dict:
        """One model call with the reactive catch; returns the reply.

        A context-exceeded failure (classified by
        :func:`~shared.context_pressure.is_context_exceeded`) becomes
        :class:`ContextOverflow`; every other exception propagates
        untouched. A usable usage observation re-anchors the estimate
        at the current view length before returning.
        """
        try:
            message = chat_fn(*args, **kwargs)
        except Exception as exc:
            if not is_context_exceeded(exc):
                raise
            logger.warning(
                "provider rejected the request as context-exceeded",
                exc_info=True)
            raise ContextOverflow(
                CONTEXT_EXCEEDED_FAILURE_TEXT) from exc
        usage = message.get("usage") or None
        if prompt_tokens(usage) is not None:
            self.observe()
        return message
