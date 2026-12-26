"""Shared context-budget statistics: one tool spec, one pure builder.

The loop, chat, and subagent engines already compute every
context-pressure statistic internally (see :mod:`shared.context_pressure`
and :mod:`shared.context_nudge`), but the model cannot inspect them
deliberately. This module composes those existing pieces into one
view the model can request:

- :data:`CONTEXT_WINDOW_STATS_TOOL_SPEC` — an OpenAI-style tool spec
  (no parameters) for a ``context_window_stats`` tool.
- :func:`build_context_stats` — the PURE builder: the engine supplies
  its live pieces (window, cap, last server-reported prompt tokens,
  observed growth, tokens appended since that report, the nudged
  flag) and gets back one stats dict.

Estimate consistency
--------------------

``estimated_current_prompt_tokens`` is the SAME figure the engines'
pre-flight guard computes (``shared.context_overflow.estimate`` / the
loop's ``ralphman.loop.context_recovery`` estimate): the last usable
server-reported prompt-token count, plus the rough estimate
(chars-per-token, :data:`shared.context_pressure.CHARS_PER_TOKEN`) of
the content appended since that observation. Because both sides use
the same anchor convention, this tool can never disagree with an
engine's refusal decision — when the stats show no room to the cliff,
the next send would provably be refused.

Malformed-input contract
------------------------

Mirrors :func:`shared.context_pressure.trigger_line` /
``budget_threshold``: unusable inputs (a window or cap that cannot be
int, a window below one, a negative cap) yield ``None`` fields — never
a crash in a best-effort stats path, never an invented zero. A missing
server report (``last_prompt_tokens=None``) is not malformed: the
window-side figures still compute, and the estimate/room/percentage
fields resolve to ``None`` (nothing usable to estimate from).
"""

from shared.context_pressure import (
    budget_limit,
    effective_reserve,
    trigger_line,
)

#: The tool name the engine registers (kept next to the spec so a
#: future wiring goal cannot drift from it).
CONTEXT_WINDOW_STATS_TOOL_NAME = "context_window_stats"

CONTEXT_WINDOW_STATS_TOOL_SPEC = {
    "type": "function",
    "function": {
        "name": CONTEXT_WINDOW_STATS_TOOL_NAME,
        "description": (
            "Inspect your context budget. The result reports the "
            "estimated current prompt-token usage versus the context "
            "window, the nudge trigger line (where pressure warnings "
            "start), the hard cliff (window minus the response cap — "
            "crossing it fails the request), and the room left to "
            "each. Call it before adding large content when you want "
            "to know how tight the context is. The usage figure is "
            "an estimate anchored on the last server-reported count "
            "plus appended content; the lines are exact."
        ),
        "parameters": {
            "type": "object",
            "properties": {},
        },
    },
}


def _usable_int(value):
    """``int(value)`` when usable, else ``None`` (skip-don't-zero)."""
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _percent(numerator, denominator):
    """The percentage rounded to one decimal, or ``None``.

    ``None`` when either side is ``None`` or the denominator is not
    positive — a percentage of garbage is garbage.
    """
    if numerator is None or denominator is None or denominator <= 0:
        return None
    return round(numerator / denominator * 100, 1)


def build_context_stats(*, context_window, max_tokens,
                        last_prompt_tokens, observed_growth=None,
                        appended_delta_tokens=0,
                        reserve=None,
                        nudge_fired=False) -> dict:
    """One context-budget stats dict for ``context_window_stats``.

    PURE: inputs in, dict out. The engine supplies its live pieces:

    - ``context_window`` / ``max_tokens`` — the window and the
      response cap (the cliff is ``context_window - max_tokens``).
    - ``last_prompt_tokens`` — the last server-confirmed prompt-token
      count (``None`` when no usable usage observation exists yet).
    - ``appended_delta_tokens`` — the rough token count of the content
      appended since that observation (the same figure the pre-flight
      guard counts; see :func:`shared.context_overflow.appended_tokens`).
    - ``observed_growth`` — the run's observed per-turn token growth
      (``None``/0 allowed: the trigger line then widens by nothing).
    - ``reserve`` — the nudge-band reserve (``None`` — the default —
      derives it via
      :func:`shared.context_pressure.effective_reserve`; an explicit
      non-negative number overrides it verbatim).
    - ``nudge_fired`` — whether the engine's nudge already fired.

    The returned dict's ``estimated_current_prompt_tokens`` is the
    same figure the pre-flight guard computes (module docstring), so
    the tool result can never disagree with the engine's refusal
    decision. Room fields clamp at 0; percentages are of the window,
    rounded to one decimal. Malformed budget inputs resolve to
    ``None`` fields (module docstring); a missing server report is
    not malformed — it leaves the estimate/room/percentage fields
    ``None`` while the window-side lines still compute.
    """
    window = _usable_int(context_window)
    cap = _usable_int(max_tokens)
    # The same derivation the nudge decision uses: None derives the
    # band-percentage reserve (and None on malformed window/cap);
    # an explicit reserve overrides it verbatim.
    keep = effective_reserve(window, cap, reserve=reserve)
    budget_ok = (
        window is not None and cap is not None and keep is not None
        and window >= 1 and cap >= 0 and keep >= 0
    )

    growth = _usable_int(observed_growth)
    if growth is not None and growth < 0:
        growth = 0

    reported = _usable_int(last_prompt_tokens)
    delta = _usable_int(appended_delta_tokens)
    if delta is not None and delta < 0:
        delta = 0

    cliff = budget_limit(window, cap) if budget_ok else None
    line = (trigger_line(window, cap, keep, growth=growth or 0)
            if budget_ok else None)

    if not budget_ok or reported is None:
        estimate = None
    else:
        # Same composition as shared.context_overflow.estimate: the
        # last usable report plus the appended content since it.
        estimate = max(0, reported + (delta or 0))

    def room_to(target):
        if estimate is None or target is None:
            return None
        return max(0, target - estimate)

    return {
        "window": window if budget_ok else None,
        "max_tokens": cap if budget_ok else None,
        "last_reported_prompt_tokens": reported,
        "estimated_current_prompt_tokens": estimate,
        "observed_growth": growth,
        "trigger_line": line,
        "cliff_line": cliff,
        "room_to_cliff": room_to(cliff),
        "room_to_trigger": room_to(line),
        "usage_percent": _percent(estimate, window if budget_ok else None),
        "trigger_percent": _percent(line, window if budget_ok else None),
        "nudge_fired": bool(nudge_fired),
    }
