"""Shared context-pressure arithmetic for loop and agent runs.

The chat engine grew its own context-pressure machinery (the nudge
threshold, the once-per-turn nudge, the compaction tool) inside
``ralphman/chat_engine``. The loop engine and the subagent runner need
the same *concepts* — how much usable room is left in the context
window, when to nudge the model, and how to shrink tool results —
without the chat's store-backed compaction. This module is the single
source of truth for the shared concepts:

- :func:`prompt_tokens` — the prompt-token count of one call (never
  zeros, never garbage).
- :func:`budget_threshold` — the derived token-budget trigger: a
  nudge is due when the last prompt exceeds the derived trigger line
  ``context_window - max_tokens - reserve - widening``.
- :class:`NudgeDecision` — the once-per-run nudge state machine:
  track the last known prompt tokens and per-turn growth, nudge at
  most once (over a growth-widened band), skip when nothing is
  compactable.
- :func:`nudge_text` — the nudge wording (generalised from the chat's
  ``COMPACT_NUDGE_TEXT``).
- :func:`is_context_exceeded` — the conservative classifier for a
  provider's context-exceeded 400, shared by the loop, the chat turn,
  and the subagent so every engine recognises the same failure
  signature.
- :func:`collapse_tool_results` — the within-run compaction primitive:
  replace older tool results with a pointer-style placeholder while
  keeping the most recent ones verbatim, without touching the input
  list. The pointer does NOT embed the summary: the summary already
  reaches later context once via the compact tool call that triggered
  the collapse (its argument/result survive in the conversation), so
  repeating it into every collapsed row would duplicate it.

Why a token budget instead of a percent of the window
-----------------------------------------------------

The hard cliff is ``prompt + max_tokens > context_window``: the model
must fit its prompt AND its response reservation into the window, and
servers never truncate the request — crossing the cliff is a 400 that
kills the run. A fixed percent-of-window trigger is blind to the
response cap: at 80% of a 128k window there is ~25k tokens of runway,
but a 16,384 ``max_tokens`` reservation puts the real cliff at ~89%, so
one advisory nudge fired far too early relative to the cliff. The
budget trigger keys on what the engines actually know — the window, the
response cap, and the last observed prompt — so the warning scales with
the usable headroom.

The early-warning band sits between the trigger line and the cliff.
Its reserve is a percentage of the band (:data:`NUDGE_RESERVE_BAND_PERCENT`,
derived by :func:`effective_reserve`) floored at
:data:`NUDGE_RESERVE_TOKENS`; on top of the reserve the band widens
by the run's observed per-turn growth (see
:class:`NudgeDecision`). Why the
widening exists: a fixed band narrower than one turn's growth is
structurally skippable — the trigger only ever compares the LAST
OBSERVED prompt against the line, so a single agent-style turn (large
heredoc commands, big read outputs — routinely 2k-4k tokens) can jump
straight over the band and past the cliff, and the nudge never fires
at all. The observed growth restores the band's original design
intent ("covers one turn's growth") with real data instead of a guess.
The widening is capped (a fraction of the trigger-to-cliff band, with
an absolute ceiling) so an absurdly large observed turn can never
push the trigger line down to where the engine can no longer act on
the nudge. A run with no growth history (its first steps) triggers
exactly on the fixed floor, as a fixed band always has.

Design notes
------------

Token math reuses :func:`shared.token_usage.call_usage` for parsing
the raw OpenAI-style usage dict, so the skip-don't-zero convention
(missing or malformed usage -> ``None``, never ``0``) is shared, not
duplicated.

The nudge decision is a small stateful helper the callers drive; its
contract (call order, reset per run) is documented on
:meth:`NudgeDecision.observe`.
"""

from shared.token_usage import call_usage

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


#: The FLOOR of the early-warning band between the trigger line and
#: the response cap's cliff (see the module docstring). The effective
#: reserve is a percentage of the band (window minus cap) —
#: :data:`NUDGE_RESERVE_BAND_PERCENT` — floored at this value so tiny
#: bands keep the historic fixed reserve. On top of the reserve the
#: band widens by the run's observed per-turn growth
#: (:class:`NudgeDecision`), which is what makes the band unskippable
#: by a single large turn.
NUDGE_RESERVE_TOKENS = 512

#: The nudge-band reserve as a percentage of the band (context window
#: minus the response cap), floored at :data:`NUDGE_RESERVE_TOKENS`.
#: A percentage of the band self-scales across window/cap
#: configurations: a real run (window 131,072, cap 16,384) with only a
#: fixed ~0.5k floor left essentially no warning room beyond the nudge
#: text itself, and a model that ignored the nudge grew straight past
#: the cliff. Derivation lives in :func:`effective_reserve`.
NUDGE_RESERVE_BAND_PERCENT = 0.03

#: The maximum share of the trigger-to-cliff band that the observed
#: per-turn growth may widen by. Keeps the widened trigger line at
#: least this fraction of the way back toward the fixed-reserve line,
#: so an absurdly large observed turn can never move the line down to
#: where the engine can no longer act on the nudge.
GROWTH_WIDENING_MAX_FRACTION = 0.5

#: Absolute ceiling on the growth widening, in tokens. The fraction
#: cap alone is relative — on a huge window it would still allow a
#: very large widening in absolute terms; this keeps the band sane
#: regardless of window size.
GROWTH_WIDENING_MAX_TOKENS = 16384

#: The estimate's character-per-token ratio for content appended since
#: the last usage observation. Coarse on purpose: the estimate is a
#: pre-flight guard, not a tokenizer.
CHARS_PER_TOKEN = 4



def prompt_tokens(usage) -> int | None:
    """The prompt-token count one model call reported.

    ``usage`` is one model call's raw OpenAI-style usage dict (or
    None). Returns ``None`` — never a zero or a garbage number — when
    the usage is missing, malformed, or carries no usable
    prompt-token count (see :func:`shared.token_usage.call_usage` for
    the parsing rules). A genuine zero-prompt call is not garbage: it
    returns ``0``.
    """
    call = call_usage(usage)
    if call is None:
        return None
    return call["prompt"]


def budget_threshold(last_prompt_tokens, context_window, max_tokens,
                     reserve=None, growth=0) -> bool:
    """Whether the token budget says a pressure nudge is due.

    The trigger line is ``context_window - max_tokens - reserve -
    widening``: the window minus the response reservation the next
    call must fit, minus the nudge-band reserve (``None`` — the
    default — derives it via :func:`effective_reserve`; an explicit
    non-negative number overrides it verbatim), minus the growth
    widening. ``growth`` is the observed per-turn token growth of this
    run (0 when unknown); the widening moves the line earlier by the
    growth so one turn cannot skip the band — but only up to
    :data:`GROWTH_WIDENING_MAX_FRACTION` of the trigger-to-cliff
    band, further capped at :data:`GROWTH_WIDENING_MAX_TOKENS`. The
    nudge is due when ``last_prompt_tokens`` is not None and exceeds
    the line.

    Malformed inputs (missing/non-numeric counts, a window or cap that
    is not usable) resolve to ``False`` — never a nudge over garbage
    data, and never a crash in a best-effort advisory path.
    """
    if last_prompt_tokens is None:
        return False
    try:
        window = int(context_window)
    except (TypeError, ValueError):
        return False
    try:
        cap = int(max_tokens)
    except (TypeError, ValueError):
        return False
    keep = effective_reserve(window, cap, reserve=reserve)
    if keep is None or window < 1 or cap < 0:
        return False
    return last_prompt_tokens > trigger_line(
        window, cap, keep, growth=growth)



def effective_reserve(context_window, max_tokens, reserve=None) -> int | None:
    """The effective nudge-band reserve for one run's budget inputs.

    ``max(NUDGE_RESERVE_TOKENS, int(band * NUDGE_RESERVE_BAND_PERCENT))``
    where ``band = context_window - max_tokens``: a percentage of the
    band self-scales across window/cap configurations, with the fixed
    floor keeping tiny bands on the historic fixed reserve. An
    explicit ``reserve`` overrides the derivation verbatim (negative
    values are not usable).

    ``None`` when the window or cap is unusable AND no explicit
    reserve was given — the malformed-input contract that feeds
    :func:`trigger_line` / :func:`budget_threshold`. An explicit
    non-negative ``reserve`` is usable on its own (the malformed
    window/cap never get consulted), so a garbage band combined with
    a valid override still derives a line from the override.
    """
    if reserve is not None:
        try:
            keep = int(reserve)
        except (TypeError, ValueError):
            return None
        return keep if keep >= 0 else None
    try:
        window = int(context_window)
    except (TypeError, ValueError):
        return None
    try:
        cap = int(max_tokens)
    except (TypeError, ValueError):
        return None
    if window < 1 or cap < 0:
        return None
    band = window - cap
    return max(NUDGE_RESERVE_TOKENS, int(band * NUDGE_RESERVE_BAND_PERCENT))


def trigger_line(context_window, max_tokens, reserve=None, growth=0) -> int | None:
    """The nudge trigger line for one run's budget inputs.

    ``context_window - max_tokens - reserve - widening`` (see
    :func:`budget_threshold`): ``reserve`` is ``None`` by default —
    the band-percentage reserve derived by :func:`effective_reserve` —
    or an explicit non-negative override. The widening is derived
    from the observed per-turn ``growth``, capped at
    :data:`GROWTH_WIDENING_MAX_FRACTION` of the trigger-to-cliff band
    and at :data:`GROWTH_WIDENING_MAX_TOKENS` in absolute terms. A
    non-positive growth widens by nothing, so the line is the plain
    fixed-reserve line. ``None`` when the budget inputs are unusable
    (the same malformed-input contract as :func:`budget_threshold`).
    """
    try:
        window = int(context_window)
    except (TypeError, ValueError):
        return None
    try:
        cap = int(max_tokens)
    except (TypeError, ValueError):
        return None
    keep = effective_reserve(window, cap, reserve=reserve)
    if keep is None or window < 1 or cap < 0:
        return None
    return window - cap - keep - growth_widening(
        window, cap, keep, growth=growth)


def growth_widening(context_window, max_tokens, reserve,
                    growth=0) -> int:
    """How far the observed turn growth widens the trigger band.

    The widened line sits at least
    ``GROWTH_WIDENING_MAX_FRACTION`` of the way toward the cliff from
    the fixed-reserve line, and the widening never exceeds
    :data:`GROWTH_WIDENING_MAX_TOKENS` in absolute terms. ``growth <=
    0`` (no history) widens by nothing. Malformed inputs resolve to 0.
    """
    if growth is None:
        return 0
    try:
        window = int(context_window)
        cap = int(max_tokens)
        keep = int(reserve)
        grew = int(growth)
    except (TypeError, ValueError):
        return 0
    if window < 1 or cap < 0 or keep < 0 or grew <= 0:
        return 0
    band = window - cap  # cliff minus 0-token reserve: the widest band
    fraction_cap = int(band * GROWTH_WIDENING_MAX_FRACTION)
    if fraction_cap <= 0:
        return 0
    return min(grew, fraction_cap, GROWTH_WIDENING_MAX_TOKENS)


def budget_limit(context_window, max_tokens) -> int | None:
    """The hard token ceiling one request must stay under.

    The cliff is ``context_window - max_tokens``: the request's prompt
    plus its response reservation must fit the window, and servers never
    truncate — crossing the cliff is a 400 that kills the run. Unlike
    :func:`budget_threshold` this carries no reserve: the reserve covers
    the advisory nudge's early-warning band, while the pre-flight check
    in :mod:`ralphman.loop.context_recovery` refuses only requests that
    provably cross the cliff itself.

    Malformed inputs (a window or cap that is not usable, a window below
    one) resolve to ``None`` — never a ceiling computed from garbage.
    """
    try:
        window = int(context_window)
    except (TypeError, ValueError):
        return None
    try:
        cap = int(max_tokens)
    except (TypeError, ValueError):
        return None
    if window < 1 or cap < 0:
        return None
    return window - cap


# Re-exported from :mod:`shared.context_nudge` (the nudge state
# machine, wording, and collapse primitive moved there; the budget
# arithmetic stays here). The import sits at the END of this module:
# shared.context_nudge imports this module's arithmetic, so a top-of-
# file re-export would be a circular import at load time. Existing
# ``from shared.context_pressure import ...`` call sites keep working.
from shared.context_nudge import (  # noqa: F401,E402
    COLLAPSED_PLACEHOLDER,
    COMPACT_NUDGE_TEXT,
    DEFAULT_KEEP_RECENT,
    NudgeDecision,
    collapse_tool_results,
    estimate_tokens,
    message_tokens,
    messages_delta_tokens,
    nudge_text,
)


def is_context_exceeded(exc: BaseException) -> bool:
    """Whether ``exc`` is a provider context-exceeded failure.

    Conservative on purpose: a wrong "yes" relabels a real failure,
    and a wrong "no" loses a recoverable path — but an aggressive match
    would relabel unrelated 400s (auth, bad request shape) as context
    problems. Classification requires *both* an unambiguous signal and
    a context signature:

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


def exceeds_budget(tokens, context_window, max_tokens) -> bool:
    """Whether ``tokens`` provably crosses the hard budget cliff.

    ``tokens`` is a prompt-token estimate; the cliff is
    :func:`budget_limit` (``context_window - max_tokens``). Missing or
    malformed inputs resolve to ``False`` — never a refusal over
    garbage data.
    """
    if tokens is None:
        return False
    limit = budget_limit(context_window, max_tokens)
    if limit is None:
        return False
    return tokens > limit



