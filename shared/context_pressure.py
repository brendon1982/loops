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
  nudge is due when the last prompt exceeds
  ``context_window - max_tokens - reserve``.
- :class:`NudgeDecision` — the once-per-run nudge state machine:
  track the last known prompt tokens, nudge at most once, skip when
  nothing is compactable.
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

The reserve (:data:`NUDGE_RESERVE_TOKENS`) sits between the trigger
line and the cliff: it covers the injected nudge message itself plus
one turn's growth, so the nudge fires while there is still room to act
on it.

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

#: Default number of most-recent tool results kept verbatim by
#: :func:`collapse_tool_results`.
DEFAULT_KEEP_RECENT = 2

#: The reserve between the trigger line and the response cap's cliff
#: (see the module docstring). A few hundred tokens is plenty: it
#: covers the injected nudge message plus one turn's growth before the
#: next observation.
NUDGE_RESERVE_TOKENS = 512

#: The estimate's character-per-token ratio for content appended since
#: the last usage observation. Coarse on purpose: the estimate is a
#: pre-flight guard, not a tokenizer.
CHARS_PER_TOKEN = 4

#: The context-pressure nudge, generalised from the chat's
#: ``COMPACT_NUDGE_TEXT``: the loop and the subagent share it — their
#: wording states the computed room and that older tool results will be
#: compacted. The chat keeps its own wording intact (it names its
#: compact tool call).
COMPACT_NUDGE_TEXT = (
    "Context has roughly {room} tokens of room left before the "
    "response cap. Older tool results will be compacted before "
    "continuing."
)

#: The placeholder content a collapsed tool result carries. It is a
#: pointer, not a carrier: it deliberately does NOT embed the summary —
#: the summary already survives in the compact tool call the model made
#: (its argument and confirmation result are never collapsed), so
#: duplicating it into every collapsed row would put it into context
#: once per row.
COLLAPSED_PLACEHOLDER = "[Earlier tool result dropped to save context.]"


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
                     reserve=NUDGE_RESERVE_TOKENS) -> bool:
    """Whether the token budget says a pressure nudge is due.

    The trigger line is ``context_window - max_tokens - reserve``: the
    window minus the response reservation the next call must fit, minus
    the reserve covering the nudge message and one turn's growth. The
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
    try:
        keep = int(reserve)
    except (TypeError, ValueError):
        return False
    if window < 1 or cap < 0 or keep < 0:
        return False
    return last_prompt_tokens > window - cap - keep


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


def nudge_text(room_tokens: int) -> str:
    """The nudge wording for one remaining-room value."""
    return COMPACT_NUDGE_TEXT.format(room=room_tokens)


def _has_tool_results(messages) -> bool:
    """Whether any message is a tool result with an id."""
    return any(
        isinstance(m, dict) and m.get("role") == "tool" and m.get("tool_call_id")
        for m in messages
    )


class NudgeDecision:
    """Once-per-run context-pressure nudge state machine.

    Mirrors the chat engine's turn loop: the caller feeds each model
    call's raw usage dict through :meth:`observe` and asks
    :meth:`should_nudge` (with the current message list and the budget
    inputs) before the next call. The contract:

    - **Per run.** Construct one instance per loop/agent run; the
      "at most once" guard is per instance. A new run gets a new
      instance (a fresh iteration is a new run for the loops).
    - **Nudge at most once.** ``should_nudge`` returns ``True`` at
      most once per instance, ever.
    - **Budget check.** A nudge is only due when the last known prompt
      tokens exceed :func:`budget_threshold` — the window minus the
      response cap minus the reserve.
    - **Nothing compactable -> skip.** When the message list carries no
      tool results at all there is nothing to collapse and the nudge
      stays suppressed (not consumed) — a later call with tool results
      can still trigger it.
    - **Token tracking.** ``observe`` remembers the prompt-token count
      from the most recent call whose usage was usable; calls with
      missing or malformed usage leave the last known count unchanged.
    """

    def __init__(self) -> None:
        self.last_prompt_tokens: int | None = None
        self.nudged: bool = False

    def observe(self, usage, context_window=None) -> int | None:
        """Record one model call's raw usage dict.

        Usable usage updates :attr:`last_prompt_tokens`; unusable usage
        is skipped — the last known count is never zeroed (the
        skip-don't-zero convention). Returns the recorded prompt-token
        count when the usage was usable and ``None`` when it was
        skipped, so a caller that needs to know *whether* this call
        moved the anchor (the loop's recovery estimate) can tell the
        two apart without re-reading state. ``context_window`` is
        accepted for call compatibility: the budget comparison happens
        at nudge time, where the engine's real window and response cap
        are known.
        """
        tokens = prompt_tokens(usage)
        if tokens is not None:
            self.last_prompt_tokens = tokens
        return tokens

    def should_nudge(self, messages, *, context_window, max_tokens,
                     reserve=NUDGE_RESERVE_TOKENS) -> bool:
        """Whether to inject the nudge message before the next call.

        ``messages`` is the current in-memory API message list (only
        its shape is inspected: whether anything is compactable).
        ``context_window`` and ``max_tokens`` are the engine's budget
        inputs (see :func:`budget_threshold`). Returns ``True`` at most
        once per instance; the guard is consumed only when a nudge is
        actually due, so a suppressed (nothing-compactable) check does
        not burn the one nudge.
        """
        if self.nudged:
            return False
        if not budget_threshold(self.last_prompt_tokens, context_window,
                                max_tokens, reserve=reserve):
            return False
        if not _has_tool_results(messages):
            return False
        self.nudged = True
        return True

    def room_left(self, context_window, max_tokens,
                  reserve=NUDGE_RESERVE_TOKENS) -> int | None:
        """Tokens between the last prompt and the budget trigger line.

        The nudge wording interpolates this number, so it is the value
        the decision was made against. ``None`` when the last prompt
        is unknown or the budget inputs are unusable.
        """
        if self.last_prompt_tokens is None:
            return None
        try:
            window = int(context_window)
            cap = int(max_tokens)
            keep = int(reserve)
        except (TypeError, ValueError):
            return None
        if window < 1 or cap < 0 or keep < 0:
            return None
        return max(0, window - cap - keep - self.last_prompt_tokens)


def collapse_tool_results(messages, summary=None,
                          keep_recent=DEFAULT_KEEP_RECENT):
    """Collapse older tool results in ``messages``, returning a new list.

    The within-run compaction primitive for loops and the subagent — the
    analogue of the chat's store-based stripping. Every tool-result
    message except the most recent ``keep_recent`` has its ``content``
    replaced by the pointer placeholder (:data:`COLLAPSED_PLACEHOLDER`);
    the most recent ones are kept verbatim. Non-tool messages pass
    through unchanged. ``summary`` is accepted for call compatibility
    but intentionally unused: the placeholder is a pointer, and the
    summary itself survives in the compact tool call that triggered
    the collapse.

    Invariants:

    - **The input list is never touched.** A new list is built; the
      collapsed messages are shallow copies, so the caller's dicts,
      their key order, and any extra keys survive untouched.
    - **Ids stay aligned.** ``tool_call_id`` is preserved and message
      order is preserved, so a placeholder still answers its
      assistant message's ``tool_calls`` entry — the API view stays
      well-formed (a tool result missing its id breaks the next call).
    - ``keep_recent`` counts *tool results*, not messages: fewer than
      ``keep_recent`` tool results means nothing is collapsed (but a
      new list is still returned).
    """
    messages = list(messages)
    total = sum(
        1 for m in messages
        if isinstance(m, dict) and m.get("role") == "tool"
    )
    if total <= keep_recent:
        return messages
    placeholder = COLLAPSED_PLACEHOLDER
    drop_until_index = total - keep_recent
    seen = 0
    result = []
    for message in messages:
        if (
            isinstance(message, dict)
            and message.get("role") == "tool"
            and message.get("tool_call_id")
        ):
            seen += 1
            if seen <= drop_until_index:
                collapsed = dict(message)
                collapsed["content"] = placeholder
                result.append(collapsed)
                continue
        result.append(message)
    return result
