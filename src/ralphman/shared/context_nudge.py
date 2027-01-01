"""The once-per-run context-pressure nudge state machine and wording.

Extracted from :mod:`shared.context_pressure` (which keeps the shared
budget arithmetic — window, cap, trigger line, growth widening, the
exceeded-budget classifier). The engines drive one
:class:`NudgeDecision` per run: each model call's raw usage dict goes
through :meth:`NudgeDecision.observe`, and :meth:`NudgeDecision.should_nudge`
(with the current message list and the budget inputs) decides whether
to inject the advisory nudge before the next call.

The band the decision works over is growth-aware (see the parent
module's docstring for the failure mode it fixes): the decision
remembers the observed per-turn token growth and widens the
early-warning band by it, so a single agent-style turn cannot jump
over the band between the trigger line and the cliff and skip the
nudge entirely.

The nudge wording (:func:`nudge_text`) interpolates
:meth:`NudgeDecision.room_left`, measured against the same widened
trigger line the decision was made against.

The parent module re-exports every public name of this module (it
lives at the END of the parent, after the arithmetic this module
imports), so ``from ralphman.shared.context_pressure import ...`` call sites
keep working. Import this module first when in doubt — importing the
parent first while this module is still loading is a circular import.
"""

from .context_pressure import (
    CHARS_PER_TOKEN,
    budget_threshold,
    growth_widening,
    prompt_tokens,
    trigger_line,
)

#: Default number of most-recent tool results kept verbatim by
#: :func:`collapse_tool_results`.
DEFAULT_KEEP_RECENT = 2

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
      response cap minus the nudge-band reserve (a percentage of the
      band, derived in :func:`shared.context_pressure.effective_reserve`)
      minus the growth widening.
    - **Growth-aware band.** ``observe`` also remembers the per-turn
      growth (the delta between consecutive usable observations, kept
      as the max of the most recent turn's growth). ``should_nudge``
      widens the early-warning band by that growth, so one agent-style
      turn cannot jump over the band between the trigger line and the
      cliff (see the module docstring for the failure mode).
    - **Nothing compactable -> skip.** When the message list carries no
      tool results at all there is nothing to collapse and the nudge
      stays suppressed (not consumed) — a later call with tool results
      can still trigger it.
    - **Token tracking.** ``observe`` remembers the prompt-token count
      from the most recent call whose usage was usable; calls with
      missing or malformed usage leave the last known count and the
      growth figure unchanged.
    """

    def __init__(self) -> None:
        self.last_prompt_tokens: int | None = None
        #: The observed per-turn token growth (delta between the last
        #: two usable observations): how fast the context actually
        #: grows, fed back into the trigger band. ``None`` until a
        #: second usable observation exists.
        self.observed_growth: int | None = None
        self.nudged: bool = False

    def observe(self, usage, context_window=None) -> int | None:
        """Record one model call's raw usage dict.

        Usable usage updates :attr:`last_prompt_tokens` and, when a
        previous usable observation exists, the growth figure
        (``max(observed_growth, tokens - previous)``, floored at 0 —
        a shrink from compaction does not erase the growth signal).
        Unusable usage is skipped — the last known count and the
        growth figure are never zeroed (the skip-don't-zero
        convention). Returns the recorded prompt-token count when the
        usage was usable and ``None`` when it was skipped, so a caller
        that needs to know *whether* this call moved the anchor (the
        loop's recovery estimate) can tell the two apart without
        re-reading state. ``context_window`` is accepted for call
        compatibility: the budget comparison happens at nudge time,
        where the engine's real window and response cap are known.
        """
        tokens = prompt_tokens(usage)
        if tokens is not None:
            if self.last_prompt_tokens is not None:
                delta = tokens - self.last_prompt_tokens
                seen = self.observed_growth or 0
                self.observed_growth = max(seen, max(0, delta))
            self.last_prompt_tokens = tokens
        return tokens

    def should_nudge(self, messages, *, context_window, max_tokens,
                     reserve=None) -> bool:
        """Whether to inject the nudge message before the next call.

        ``messages`` is the current in-memory API message list (only
        its shape is inspected: whether anything is compactable).
        ``context_window`` and ``max_tokens`` are the engine's budget
        inputs (see :func:`budget_threshold`); ``reserve`` is ``None``
        by default — the band-percentage reserve derived by
        :func:`shared.context_pressure.effective_reserve` — or an
        explicit override. The trigger band is widened by
        :attr:`observed_growth` (capped — see :func:`growth_widening`),
        so a fast-growing run is nudged before its next turn can skip
        the band. Returns ``True`` at
        most once per instance; the guard is consumed only when a
        nudge is actually due, so a suppressed (nothing-compactable)
        check does not burn the one nudge.
        """
        if self.nudged:
            return False
        if not budget_threshold(self.last_prompt_tokens, context_window,
                                max_tokens, reserve=reserve,
                                growth=self.observed_growth or 0):
            return False
        if not _has_tool_results(messages):
            return False
        self.nudged = True
        return True

    def room_left(self, context_window, max_tokens, reserve=None) -> int | None:
        """Tokens between the last prompt and the budget trigger line.

        ``reserve`` follows :meth:`should_nudge` (``None`` — the
        derived band-percentage reserve — or an explicit override).
        The nudge wording interpolates this number, so it is computed
        against the SAME growth-widened trigger line that
        :meth:`should_nudge` decided against (never a bare fixed-reserve
        line): it is the value the decision was made against. ``None``
        when the last prompt is unknown or the budget inputs are
        unusable.
        """
        if self.last_prompt_tokens is None:
            return None
        line = trigger_line(context_window, max_tokens, reserve=reserve,
                            growth=self.observed_growth or 0)
        if line is None:
            return None
        return max(0, line - self.last_prompt_tokens)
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


# These names lived in :mod:`shared.context_pressure` before the
# split; the parent re-exports them from this module, and external
# callers may import from either module.
__all__ = [
    "COLLAPSED_PLACEHOLDER",
    "COMPACT_NUDGE_TEXT",
    "DEFAULT_KEEP_RECENT",
    "NudgeDecision",
    "collapse_tool_results",
    "estimate_tokens",
    "message_tokens",
    "messages_delta_tokens",
    "nudge_text",
]
