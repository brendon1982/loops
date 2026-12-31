"""Context-overflow detection for the chat turn and the subagent run.

Both engines refuse to send a model request that provably cannot fit
the context window, and both translate a provider context-exceeded
failure into the same legible, user-facing diagnosis instead of a raw
400. This module is the shared detection core the two engines drive
around their model calls:

- :func:`over_budget` — the pre-flight check: the last observed prompt
  tokens plus the content appended since that observation (counted at
  :data:`shared.context_pressure.CHARS_PER_TOKEN` characters per
  token) must stay under the hard cliff (``context_window -
  max_tokens``, see :func:`shared.context_pressure.budget_limit`).
  Coarse by design: the check fires only on a provable crossing — a
  false positive would kill a working turn, which is worse than a
  caught 400. The engines' reactive catch
  (:func:`shared.context_pressure.is_context_exceeded`) covers a
  mis-estimated request the server still rejects.
- The failure texts (:data:`CONTEXT_EXCEEDED_FAILURE_TEXT` for the
  chat, :data:`SUBAGENT_CONTEXT_OVERFLOW_ERROR` for the subagent run)
  name the overflow; the chat's wording carries the manual recovery
  lever (branching from an earlier point). Neither engine attempts
  automatic recovery here (no rewind, no forced collapse) — by
  decision, recovery is deferred until it is actually needed.

The estimate math (anchor + chars-per-token of appended content)
mirrors the loop's ``ralphman.loop.context_recovery``: the last
usable usage observation anchors the count and everything appended
after the observation moves the anchor to itself. The chat and the
subagent are deliberately *not* wired into the loop package (each
engine drives its own :class:`shared.context_pressure.NudgeDecision`
for the anchor; the subagent package never imports ``ralphman.loop``).
"""

from __future__ import annotations

from shared.context_pressure import (
    CHARS_PER_TOKEN,
    exceeds_budget,
    message_tokens,
)

#: The user-facing failure text both engines report when the next
#: request provably exceeds the context window (pre-flight) or the
#: provider rejects it as context-exceeded (reactive). Written for
#: users, not models: it names the condition and, for the chat, the
#: manual recovery lever — branching from an earlier point. Deliberately
#: short; no automatic recovery is attempted.
CONTEXT_EXCEEDED_FAILURE_TEXT = (
    "This conversation exceeded the model's context window, so the "
    "turn was stopped without sending the request. To recover, start "
    "a new branch from an earlier message (or compact the "
    "conversation and retry)."
)

#: The error text a subagent run records when its next request
#: provably exceeds the context window (the run's ``error`` column;
#: the digest carries it to the parent chat).
SUBAGENT_CONTEXT_OVERFLOW_ERROR = (
    "context window exceeded: the next request would not fit the "
    "model's context window; the run was stopped without sending it"
)


def appended_tokens(messages, observed_len) -> int:
    """The rough token count of the content appended since the anchor.

    ``messages`` is the engine's in-memory API message list and
    ``observed_len`` the list length at the last usable usage
    observation (the engine's contract: a usable observation moves the
    anchor to ``len(messages)``). A non-positive ``observed_len``
    (nothing observed) counts everything. Between observations the
    view only grows for the anchor to be meaningful — a view rewrite
    means a successful compaction, which dropped the anchor — so no
    correction term is needed here.
    """
    if observed_len is None or observed_len <= 0:
        return sum(message_tokens(m) for m in messages)
    return sum(message_tokens(m) for m in messages[observed_len:])


def estimate(last_prompt_tokens, messages, observed_len) -> int | None:
    """The rough token estimate of the next request, or ``None``.

    ``None`` when ``last_prompt_tokens`` is ``None`` — no usable usage
    observation exists yet, so there is no anchor to estimate from
    (the pre-flight check is skipped and the reactive catch covers the
    first request). Otherwise the anchor plus the appended content at
    :data:`shared.context_pressure.CHARS_PER_TOKEN` characters per
    token (see :func:`appended_tokens`).
    """
    if last_prompt_tokens is None:
        return None
    return max(0, last_prompt_tokens
               + appended_tokens(messages, observed_len))


def over_budget(last_prompt_tokens, messages, observed_len,
                context_window, max_tokens) -> bool:
    """Whether the next request provably crosses the hard budget cliff.

    The estimate (:func:`estimate`) must stay under
    :func:`shared.context_pressure.exceeds_budget`'s cliff
    (``context_window - max_tokens``). Missing or malformed budget
    inputs — including an unusable ``context_window`` (the chat's
    setting may be absent) — resolve to ``False``: the check is
    skipped, never a refusal over garbage data.
    """
    tokens = estimate(last_prompt_tokens, messages, observed_len)
    if tokens is None:
        return False
    return exceeds_budget(tokens, context_window, max_tokens)
