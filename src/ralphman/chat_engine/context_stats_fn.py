"""The chat turn's ``context_window_stats`` tool result builder.

The chat engine offers the shared spec (``shared.context_stats``) on
every turn and dispatches a call against the turn's live context
state; this module composes that result from the pieces the turn
loop already tracks — the settings window and the turn's response
cap, the turn's :class:`~shared.context_pressure.NudgeDecision`
(last report, observed growth, nudged flag), and the SAME pre-flight
estimate :mod:`chat_engine.overflow_guard` computes
(:func:`shared.context_overflow.estimate` from the nudge anchor and
the estimate marker) — one estimate, never a second derivation, so
the tool's figure can never disagree with the guard's refusal
decision.
"""

from __future__ import annotations

import json

from ralphman.shared.context_overflow import estimate as overflow_estimate
from ralphman.shared.context_stats import build_context_stats


def context_stats_result(nudge_decision, settings, max_tokens,
                         messages, observed_len) -> str:
    """The ``context_window_stats`` tool result, JSON-serialized.

    ``nudge_decision`` is the turn's :class:`NudgeDecision` (which
    carries the usage anchor and the nudged flag, re-armed on
    compact); ``settings``/``max_tokens`` are the turn's budget
    inputs (the same pair the pre-flight guard and the nudge check
    receive); ``messages``/``observed_len`` are the CURRENT API view
    and the guard's estimate marker — the anchor position is the
    view-relative marker the guard holds, so the estimate is measured
    against the view the next request is actually built from (a
    rebuilt/compacted view carries its own marker through the guard).
    Without a usable anchor the estimate/room fields resolve to
    ``None`` while the exact lines still compute (the builder's
    skip-don't-zero contract).
    """
    stats = build_context_stats(
        context_window=settings.get("contextWindow"),
        max_tokens=max_tokens,
        last_prompt_tokens=overflow_estimate(
            nudge_decision.last_prompt_tokens, messages, observed_len),
        observed_growth=nudge_decision.observed_growth,
        appended_delta_tokens=0,
        nudge_fired=nudge_decision.nudged)
    stats["estimate_basis"] = "chat_preflight_estimate"
    return json.dumps(stats)
