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
- :func:`is_context_exceeded` — the conservative classifier for a
  provider's context-exceeded 400, so a mis-estimated request that the
  server still rejects triggers the same ladder once instead of the
  exception escaping and killing the run.

The loop's message list is disposable — the engine's contract: previous
iterations persist only through files, git, and the progress record. A
rewind therefore drops conversation history the model can re-derive from
the worktree; nothing in the store is touched.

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

from shared.context_pressure import (
    DEFAULT_KEEP_RECENT,
    NUDGE_RESERVE_TOKENS,
    NudgeDecision,
    collapse_tool_results,
    exceeds_budget,
)

logger = logging.getLogger(__name__)

#: The estimate's character-per-token ratio for content appended since
#: the last usage observation. Coarse on purpose: the estimate is a
#: pre-flight guard, not a tokenizer.
CHARS_PER_TOKEN = 4

#: The HTTP status a provider uses for an oversized request.
_CONTEXT_HTTP_STATUS = 400

#: Phrases providers use to name an oversized context window. Matched
#: against the lowercased error text, combined with the 400 status (or
#: unambiguous provider error codes) before classifying — a bare phrase
#: match is not enough.
_CONTEXT_PHRASES = (
    "context window",
    "context length",
    "context_length",
    "maximum context",
    "exceeds the maximum length",
    "prompt is too long",
    "reduce the length of the prompt",
    "input is too long",
    "too many tokens",
    "request too large",
)

#: Error codes some providers use for the same failure. These are
#: specific enough to classify without the status.
_CONTEXT_CODES = (
    "context_length_exceeded",
    "request_too_large",
)

#: The text a failed pre-flight check hands back to the engine. It
#: names the condition so the event log and the run record explain why
#: the run stopped without sending a doomed request.
CONTEXT_EXHAUSTED_ERROR = (
    "context budget exhausted: even after collapsing older tool results "
    "and rewinding the conversation, the next request would not fit the "
    "context window"
)


def estimate_tokens(text: str | None) -> int:
    """The rough token count of one text blob (chars / 4)."""
    if not text:
        return 0
    return len(text) // CHARS_PER_TOKEN


def message_tokens(message) -> int:
    """The rough token count of one message, best-effort.

    Non-dict entries and tool-call argument payloads count as their
    raw string length; anything without a usable string form counts as
    zero (never a negative or garbage number).
    """
    if not isinstance(message, dict):
        return 0
    total = estimate_tokens(message.get("content"))
    calls = message.get("tool_calls")
    if isinstance(calls, (list, tuple)):
        for call in calls:
            if not isinstance(call, dict):
                total += estimate_tokens(str(call))
                continue
            function = call.get("function") or {}
            total += estimate_tokens(function.get("name"))
            total += estimate_tokens(function.get("arguments"))
    return total


def messages_delta_tokens(messages) -> int:
    """The rough token count of a message list."""
    return sum(message_tokens(m) for m in messages)


def is_context_exceeded(exc: BaseException) -> bool:
    """Whether ``exc`` is a provider context-exceeded failure.

    Conservative on purpose: a wrong "yes" swallows a real failure into
    a pointless rewind, a wrong "no" loses a recoverable retry — but an
    aggressive match would also relabel unrelated 400s (auth, bad
    request shape) as context problems. Classification requires *both*
    an unambiguous signal and a context signature:

    - an HTTP 400 whose message mentions the context window or a
      too-long prompt (the shared clients surface provider failures as
      ``RuntimeError("HTTP 400 from <path>: <detail>")``); or
    - an error code specific to this failure (``context_length_exceeded``
      and friends), which is recognisable without the status.

    Anything else — including a 400 without the signature — is not a
    context failure and propagates untouched.
    """
    text = str(exc)
    lowered = text.lower()
    if any(code in lowered for code in _CONTEXT_CODES):
        return True
    if f"HTTP {_CONTEXT_HTTP_STATUS}" not in text:
        return False
    return any(phrase in lowered for phrase in _CONTEXT_PHRASES)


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
    ``tool_calls`` entry, which breaks the next call.

    The estimate only fires once a usage observation exists: before
    the first model call there is no anchor, and the first request
    carries the system prompt alone. The pre-flight check is skipped
    then; if that first request still crosses the cliff, the reactive
    backstop (``is_context_exceeded`` + one ladder run) covers it.

    Estimate accounting across recovery steps: a collapse shrinks the
    prefix the anchor already tokenised, so the collapse accumulator
    subtracts the collapsed content until the next usable observation
    re-anchors; a rewind drops content past the anchor, which the
    shrinking counted slice already excludes.
    """

    def __init__(self, messages: list[dict], *, context_window: int,
                 max_tokens: int,
                 reserve: int = NUDGE_RESERVE_TOKENS) -> None:
        self.messages = messages
        self.context_window = context_window
        self.max_tokens = max_tokens
        self.reserve = reserve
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
        neither the anchor nor the marker moves.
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
        count = total - DEFAULT_KEEP_RECENT
        # The anchor the estimate carries was tokenised before the
        # collapse: record the shrinkage so the next estimate stops
        # counting collapsed content (reset on the next usable
        # observation — see observe_usage).
        self._collapse_savings += sum(
            message_tokens(old) - message_tokens(new)
            for old, new in zip(before, collapsed, strict=True)
            if old is not new)
        logger.debug("engine-driven context collapse: %d tool result(s) "
                     "collapsed to the placeholder (keep_recent=%d)",
                     count, DEFAULT_KEEP_RECENT)
        emit("context_collapse_forced", {
            "collapsed": count,
            "keep_recent": DEFAULT_KEEP_RECENT,
            "stripped_chars": sum(
                len(old.get("content") or "")
                - len(new.get("content") or "")
                for old, new in zip(before, collapsed, strict=True)
                if old is not new),
        })
        return count

    def rewind(self, emit) -> bool:
        """Pop back to one earlier checkpoint; return False when none fit.

        Model-independent recovery step 2: rewind one turn boundary at
        a time (callers re-estimate between rewinds). Estimate
        accounting: the popped content is excluded from the estimate by
        the shrinking slice, so no separate adjustment is needed.

        The popped span is aligned to turn boundaries before removal: a
        checkpoint can sit just before an assistant message whose turn
        grew past it (its tool results were appended after the
        checkpoint), so a raw pop could leave the list ending on a
        ``tool_calls`` entry with its results already gone. The turn
        start — the earliest assistant message inside the popped span —
        is used instead; it is itself a checkpoint (every turn start
        is one), so the popped list always ends on a complete turn.

        Returns ``False`` only when the checkpoint list ran out — the
        seed checkpoint (system + brief) always remains, so exhaustion
        means even the seed cannot fit, which the caller reports as a
        legible failure.
        """
        if not self._checkpoints:
            return False
        target = self._checkpoints.pop()
        turn_start = next(
            (i for i in range(target, len(self.messages))
             if isinstance(self.messages[i], dict)
             and self.messages[i].get("role") == "assistant"),
            target)
        popped = messages_delta_tokens(self.messages[turn_start:])
        del self.messages[turn_start:]
        emit("context_rewind", {
            "checkpoint": turn_start,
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
