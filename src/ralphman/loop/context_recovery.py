"""The loop's context-recovery ladder: pre-flight estimation + rewind.

The loop never sends a model request that provably cannot fit the
context window. This module holds the model-independent machinery the
iteration step loop (:func:`ralphman.loop.steps.run_iteration`) drives
around each ``chat(messages)`` call:

- :class:`ContextRecovery` — per-iteration bookkeeping over the
  in-memory message list: turn-boundary checkpoints (every point where
  the list may be popped back to without orphaning an assistant
  ``tool_calls`` entry), a running estimate of the next request's prompt
  size (the last observed prompt plus the content added since that
  observation), and the recovery ladder itself — collapse older tool
  results, then rewind to earlier checkpoints, then fail legibly.
- :func:`is_context_exceeded` — re-exported from
  :mod:`shared.context_pressure` (the conservative classifier for a
  provider's context-exceeded 400): a mis-estimated request that the
  server still rejects triggers the forced recovery path
  (:meth:`ContextRecovery.recover_after_rejection`) instead of the
  exception escaping and killing the run. A server rejection is proof
  the estimate is too low, so that path collapses without consulting
  the estimate first.

The loop's message list is disposable — the engine's contract: previous
iterations persist only through files, git, and the progress record. A
rewind therefore drops conversation history the model can re-derive from
the worktree; nothing in the store is touched. A rewind lands on a
checkpoint index, which is a safe pop point by construction: checkpoints
are recorded only right before an assistant append (the seed and every
tool-calling turn), never mid-turn.

Why estimation instead of a tokenizer: the estimate only has to answer
"is this request clearly over budget?". The last call's reported prompt
tokens anchor it (the provider tokenised the whole prefix up to that
call); the content added since that observation is counted at
``CHARS_PER_TOKEN`` characters per token. The observation marker moves
to the current list length on every usable observation, so the counted
slice is exactly the growth between observations.

A coarse estimate is enough: under-estimating is caught by the reactive
backstop, and the recovery ladder's own re-estimation shrinks the list
until the budget arithmetic
(``shared.context_pressure.budget_threshold``) says it fits.
"""

from __future__ import annotations

import logging
import re

from ralphman.shared.context_pressure import (
    COLLAPSED_PLACEHOLDER,
    DEFAULT_KEEP_RECENT,
    CHARS_PER_TOKEN,
    NudgeDecision,
    collapse_tool_results,
    exceeds_budget,
    estimate_tokens,
    is_context_exceeded,
    message_tokens,
    messages_delta_tokens,
)

# Re-exported: these names lived in this module when the recovery
# ladder landed; :mod:`shared.context_pressure` owns them now (the
# chat engine and the subagent runner share the estimate math and the
# classifier and must not import this package).
__all__ = [
    "CONTEXT_EXHAUSTED_ERROR",
    "ContextRecovery",
    "estimate_tokens",
    "is_context_exceeded",
    "message_tokens",
    "messages_delta_tokens",
]

logger = logging.getLogger(__name__)

#: The text a failed pre-flight check hands back to the engine. It
#: names the condition so the event log and the run record explain why
#: the run stopped without sending a doomed request.
CONTEXT_EXHAUSTED_ERROR = (
    "context budget exhausted: even after collapsing older tool results "
    "and rewinding the conversation, the next request would not fit the "
    "context window"
)


class ContextRecovery:
    """Per-iteration pre-flight estimation and recovery over messages.

    Wraps one :class:`shared.context_pressure.NudgeDecision` per
    iteration (the "at most once" nudge guard is per iteration): the
    last observed prompt tokens anchor the estimate, and the ladder's
    collapse deliberately does *not* re-arm the nudge (there is no
    model-written summary; the model-initiated compact tool keeps its
    own re-arm semantics).

    Checkpoint contract — ``record_checkpoint`` may only be called at
    points where the message list is safe to pop back to: before an
    assistant message is appended, and after the seed. A checkpoint
    taken mid-turn could leave the popped list ending on an unanswered
    ``tool_calls`` entry, which breaks the next call. Under this
    contract a raw pop to the checkpoint index is always turn-safe —
    the only content appended after a checkpoint belongs to the turn
    the checkpoint opened.

    The estimate only fires once a usage observation exists: before
    the first model call there is no anchor, and the first request
    carries the system prompt alone. The pre-flight check is skipped
    then; if that first request still crosses the cliff, the reactive
    backstop (``is_context_exceeded`` + one ladder run) covers it.

    Estimate accounting across recovery steps: a collapse shrinks the
    prefix the anchor already tokenised, so the collapse accumulator
    subtracts the collapsed content until the next usable observation
    re-anchors; a rewind drops content past the anchor, which the
    shrinking counted slice already excludes. A rewind deliberately
    does *not* reconcile the collapse accumulator with the deleted
    span: savings recorded for rows the rewind deleted keep being
    subtracted, so when a collapse ran before the rewind the estimate
    can over-count by up to those savings. The error direction is
    conservative (an over-estimate triggers more rewind, the intended
    behavior); under-count is prevented by the ``max(0, ...)`` floor
    and the reactive backstop, and the next usable observation resets
    the accumulator. Reconciling exactly would require per-row savings
    bookkeeping the coarse estimate does not need.
    """

    def __init__(self, messages: list[dict], *, context_window: int,
                 max_tokens: int) -> None:
        self.messages = messages
        self.context_window = context_window
        self.max_tokens = max_tokens
        self.nudge = NudgeDecision()
        #: The message-list length at the last usable usage
        #: observation: the content past it (by list position) is what
        #: the estimate counts at chars-per-token on top of the
        #: observed prompt. Unusable usage does not move it
        #: (skip-don't-zero).
        self._observed_len = len(messages)
        #: Token savings from collapses applied since the last usable
        #: observation: a collapse shrinks the prefix the anchor
        #: already tokenised, and the anchor is not re-observed until
        #: the next call — without this accumulator the estimate would
        #: keep counting collapsed content that is gone. Reset on
        #: every usable observation (the fresh anchor reflects the
        #: collapsed state; keeping the savings would double-count).
        self._collapse_savings = 0
        #: Rewind checkpoints: message-list lengths safe to pop back
        #: to (never mid-turn). Newest last.
        self._checkpoints: list[int] = []


    def observe_usage(self, usage) -> None:
        """Feed one model call's raw usage dict into the estimate.

        The last known prompt tokens become the estimate's anchor and
        the marker moves to the current list length, so the estimate
        counts exactly the content added since this call. The collapse
        accumulator resets: the fresh anchor already reflects the
        collapsed state, so carrying the savings would double-count
        them. Unusable usage is skipped entirely (skip-don't-zero):
        neither the anchor nor the marker moves. The marker moves with
        the anchor, so after a ``compact`` re-arm (which clears the
        anchor) the first usable observation resets it — the pre-compact
        span a stale marker would count is never counted against the
        brand-new anchor.
        """
        tokens = self.nudge.observe(usage)
        if tokens is not None:
            self._observed_len = len(self.messages)
            self._collapse_savings = 0

    def record_checkpoint(self) -> None:
        """Record the current list length as a rewind checkpoint."""
        self._checkpoints.append(len(self.messages))

    def estimate(self) -> int | None:
        """The rough token estimate of the next request, or None.

        ``None`` when no usable usage observation exists yet — there
        is no anchor to estimate from. Otherwise the last observed
        prompt tokens plus the content added since that observation
        (at :data:`CHARS_PER_TOKEN`: the assistant turn's own message,
        its tool results, and any user messages appended after).
        """
        if self.nudge.last_prompt_tokens is None:
            return None
        since = messages_delta_tokens(self.messages[self._observed_len:])
        return max(0, self.nudge.last_prompt_tokens + since
                   - self._collapse_savings)

    def over_budget(self) -> bool:
        """Whether the estimate provably crosses the hard budget cliff.

        The cliff is ``context_window - max_tokens`` (see
        :func:`shared.context_pressure.exceeds_budget`): the request's
        prompt plus its response reservation must fit the window, and
        servers never truncate. This is deliberately *not* the advisory
        nudge line (``budget_threshold`` with the reserve): the nudge
        warns early, the pre-flight check refuses only a request that
        cannot fit at all. Without an estimate the check is skipped:
        ``False``.
        """
        estimate = self.estimate()
        if estimate is None:
            return False
        return exceeds_budget(estimate, self.context_window,
                              self.max_tokens)

    def collapse(self, emit) -> int:
        """Collapse older tool results in place; return the count.

        Model-independent recovery step 1: keep the most recent
        ``DEFAULT_KEEP_RECENT`` tool results verbatim, replace the older
        ones with the pointer placeholder. The nudge guard is *not*
        re-armed — there is no model-written summary (the model-
        initiated compact tool owns that re-arm).

        Estimate accounting: the shrinkage is recorded in the collapse
        accumulator — the anchor the estimate carries was tokenised
        before the collapse, so the accumulator subtracts the collapsed
        content from the estimate until the next usable observation
        re-anchors (reset there; see :meth:`observe_usage`).
        """
        total = sum(1 for m in self.messages
                    if isinstance(m, dict) and m.get("role") == "tool")
        if total <= DEFAULT_KEEP_RECENT:
            return 0
        before = list(self.messages)
        collapsed = collapse_tool_results(
            before, keep_recent=DEFAULT_KEEP_RECENT)
        self.messages[:] = collapsed
        if len(collapsed) != len(before):
            # Not a crash path today (collapse_tool_results preserves
            # length), but the per-row accounting below pairs rows by
            # position and a length change would silently pair the
            # wrong rows.
            raise AssertionError(
                f"collapse_tool_results changed the message length: "
                f"{len(before)} before, {len(collapsed)} after")
        count = total - DEFAULT_KEEP_RECENT
        # The anchor the estimate carries was tokenised before the
        # collapse: record the shrinkage so the next estimate stops
        # counting collapsed content (reset on the next usable
        # observation — see observe_usage). Only rows whose content
        # changed are counted, and rows already carrying the
        # placeholder are excluded: a tool result an earlier collapse
        # already shrunk must not be subtracted a second time.
        stripped_tokens = 0
        stripped_chars = 0
        for old, new in zip(before, collapsed, strict=False):
            if old is new:
                continue
            old_content = old.get("content") or ""
            new_content = new.get("content") or ""
            if old_content == new_content:
                continue
            if old_content == COLLAPSED_PLACEHOLDER:
                # Already collapsed by an earlier collapse: its
                # shrinkage was recorded then, not now.
                continue
            stripped_tokens += message_tokens(old) - message_tokens(new)
            stripped_chars += len(old_content) - len(new_content)
        self._collapse_savings += stripped_tokens
        logger.debug("engine-driven context collapse: %d tool result(s) "
                     "collapsed to the placeholder (keep_recent=%d)",
                     count, DEFAULT_KEEP_RECENT)
        emit("context_collapse_forced", {
            "collapsed": count,
            "keep_recent": DEFAULT_KEEP_RECENT,
            "stripped_chars": stripped_chars,
        })
        return count

    def rewind(self, emit) -> bool:
        """Pop back to one earlier checkpoint; return False when none fit.

        Model-independent recovery step 2: rewind one turn boundary at
        a time (callers re-estimate between rewinds). Estimate
        accounting: the popped span is exactly the checkpoint-to-now
        range, so the shrinking counted slice excludes every dropped
        byte and no separate adjustment is needed. The collapse
        accumulator is deliberately not reconciled with the deleted
        span — a rewind below the marker can leave the estimate
        over-counting by up to the savings (conservative direction;
        see the class docstring).

        The pop lands on the checkpoint index itself. Under the
        checkpoint contract (only ever recorded right before an
        assistant append — the seed and every tool-calling turn) a raw
        pop is turn-safe by construction: everything appended after
        the checkpoint belongs to the turn the checkpoint opened, so
        the list after the pop ends where the turn was safe to drop.
        Aligning forward to the earliest assistant message in the span
        instead would keep that message's turn intact but silently
        delete any non-assistant messages that precede it inside the
        span (the progress-phase and nudge user messages), and the
        anchor would still tokenise their content — the estimate would
        over-count the deleted tokens.

        Returns ``False`` only when the checkpoint list ran out — the
        seed checkpoint (system + brief) always remains, so exhaustion
        means even the seed cannot fit, which the caller reports as a
        legible failure.
        """
        if not self._checkpoints:
            return False
        target = self._checkpoints.pop()
        popped = messages_delta_tokens(self.messages[target:])
        del self.messages[target:]
        emit("context_rewind", {
            "checkpoint": target,
            "length": len(self.messages),
            "popped_tokens": popped,
        })
        return True

    def recover(self, emit) -> bool:
        """Run the recovery ladder; return True when the estimate fits.

        The deterministic, model-independent recovery: (1) collapse
        older tool results; (2) re-estimate — if the budget says it
        fits, stop; (3) rewind one turn boundary at a time,
        re-estimating after each, until it fits or the checkpoints run
        out. The advisory nudge is left to the caller's ordinary
        per-step check — it must not be what makes the difference.
        """
        if self.over_budget():
            self.collapse(emit)
            if self.over_budget():
                while self.over_budget():
                    if not self.rewind(emit):
                        return False
        return not self.over_budget()

    def recover_after_rejection(self, emit) -> bool:
        """Forced recovery after a context-exceeded rejection.

        The reactive path: the provider just rejected the request the
        estimate said fits, so the estimate is *disproven* for the
        request that was sent. The ladder must never re-consult it
        before acting — the predictive path's ``over_budget()`` gate
        would see "fits" and return True doing nothing, and the
        identical retry would draw the identical rejection.

        Instead: collapse unconditionally (engine-driven, deterministic,
        guaranteed relief that frees the older tool results regardless
        of what the estimate says), then re-estimate and proceed per
        the normal contract — stop if the estimate now fits, otherwise
        rewind one turn boundary at a time until it fits or the
        checkpoints run out.
        """
        self.collapse(emit)
        if self.over_budget():
            while self.over_budget():
                if not self.rewind(emit):
                    return False
        return not self.over_budget()
