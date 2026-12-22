"""Shared context-pressure arithmetic for loop and agent runs.

The chat engine grew its own context-pressure machinery (the
``compactAtPercent`` threshold, the once-per-turn nudge, the compaction
tool) inside ``ralphman/chat_engine``. The loop engine and the agent
runner need the same *concepts* — how full is the context window, when
to nudge the model, and how to shrink tool results — without the chat's
store-backed compaction. This module is the single source of truth for
the shared concepts:

- :func:`context_percent` — the percent of the window one call's
  prompt fills (never zeros, never garbage).
- :func:`resolve_compact_at_percent` — the validated threshold with
  the chat's fallback semantics (default 80; malformed/missing/<1
  falls back).
- :class:`NudgeDecision` — the once-per-run nudge state machine:
  track the last known percent, nudge at most once, skip when nothing
  is compactable.
- :func:`nudge_text` — the nudge wording (generalised from the chat's
  ``COMPACT_NUDGE_TEXT``).
- :func:`collapse_tool_results` — the within-run compaction primitive:
  replace older tool results with a pointer-style placeholder while
  keeping the most recent ones verbatim, without touching the input
  list. The pointer does NOT embed the summary: the summary already
  reaches later context once via the compact tool call that triggered
  the collapse (its argument/result survive in the conversation), so
  repeating it into every collapsed row would duplicate it.

Design notes
------------

Percent math reuses :func:`shared.token_usage.call_usage` for parsing
the raw OpenAI-style usage dict, so the skip-don't-zero convention
(missing or malformed usage -> ``None``, never ``0``) is shared, not
duplicated. ``context_percent`` also returns ``None`` for a missing,
zero, or negative window.

The nudge decision is a small stateful helper the callers drive; its
contract (call order, reset per run) is documented on
:meth:`NudgeDecision.observe`.
"""

from shared.token_usage import call_usage

#: Fallback threshold when the ``compactAtPercent`` setting is missing
#: or invalid — the same fallback the chat engine uses.
COMPACT_AT_PERCENT_DEFAULT = 80

#: Default number of most-recent tool results kept verbatim by
#: :func:`collapse_tool_results`.
DEFAULT_KEEP_RECENT = 2

#: The context-pressure nudge, generalised from the chat's
#: ``COMPACT_NUDGE_TEXT``. Loops and the agent have no compact tool, so
#: the wording points at dropping old tool results instead of calling
#: one. The chat keeps its own wording intact.
COMPACT_NUDGE_TEXT = (
    "Context is at {percent}% of the window. Older tool results will be "
    "summarized and dropped before continuing."
)

#: The placeholder content a collapsed tool result carries. It is a
#: pointer, not a carrier: it deliberately does NOT embed the summary —
#: the summary already survives in the compact tool call the model made
#: (its argument and confirmation result are never collapsed), so
#: duplicating it into every collapsed row would put it into context
#: once per row.
COLLAPSED_PLACEHOLDER = (
    "[Earlier tool result dropped to save context. "
    "See the compact tool call's summary.]"
)


def context_percent(usage, context_window) -> int | None:
    """Rounded percent of ``context_window`` the call's prompt fills.

    ``usage`` is one model call's raw OpenAI-style usage dict (or None);
    ``context_window`` is the configured window size in tokens. Returns
    ``None`` — never a zero or a garbage number — when either side is
    missing or unusable:

    - usage missing/malformed/no prompt-token count (see
      :func:`shared.token_usage.call_usage` for the parsing rules);
    - window missing, non-numeric, or smaller than 1 token.

    Otherwise returns ``round(prompt_tokens * 100 / context_window)``.
    """
    call = call_usage(usage)
    if call is None:
        return None
    try:
        window = int(context_window)
    except (TypeError, ValueError):
        return None
    if window < 1:
        return None
    return round(call["prompt"] * 100 / window)


def resolve_compact_at_percent(settings) -> int:
    """Return the validated ``compactAtPercent`` threshold.

    Falls back to :data:`COMPACT_AT_PERCENT_DEFAULT` when the setting
    is missing, malformed, or below 1 — the same fallback semantics as
    the chat engine's threshold lookup: a caller must never break over
    a settings value. ``settings`` may be ``None``.
    """
    try:
        value = int((settings or {}).get("compactAtPercent"))
    except (TypeError, ValueError):
        return COMPACT_AT_PERCENT_DEFAULT
    if value < 1:
        return COMPACT_AT_PERCENT_DEFAULT
    return value


def nudge_text(percent: int) -> str:
    """The nudge wording for one percent value."""
    return COMPACT_NUDGE_TEXT.format(percent=percent)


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
    :meth:`should_nudge` (with the current message list and settings)
    before the next call. The contract:

    - **Per run.** Construct one instance per loop/agent run; the
      "at most once" guard is per instance. A new run gets a new
      instance (a fresh iteration is a new run for the loops).
    - **Nudge at most once.** ``should_nudge`` returns ``True`` at
      most once per instance, ever.
    - **Threshold check.** A nudge is only due when the last known
      percent reaches ``resolve_compact_at_percent(settings)``.
    - **Nothing compactable -> skip.** When the message list carries no
      tool results at all there is nothing to collapse and the nudge
      stays suppressed (not consumed) — a later call with tool results
      can still trigger it.
    - **Percent tracking.** ``observe`` remembers the percent from the
      most recent call whose usage was usable; calls with missing or
      malformed usage leave the last known percent unchanged.
    """

    def __init__(self) -> None:
        self.last_percent: int | None = None
        self.nudged: bool = False

    def observe(self, usage, context_window) -> None:
        """Record one model call's raw usage dict and window.

        Usable usage with a usable window updates :attr:`last_percent`;
        unusable usage or window is skipped — the last known percent is
        never zeroed (the skip-don't-zero convention).
        """
        percent = context_percent(usage, context_window)
        if percent is not None:
            self.last_percent = percent

    def should_nudge(self, messages, settings) -> bool:
        """Whether to inject the nudge message before the next call.

        ``messages`` is the current in-memory API message list (only
        its shape is inspected: whether anything is compactable).
        Returns ``True`` at most once per instance; the guard is
        consumed only when a nudge is actually due, so a suppressed
        (nothing-compactable) check does not burn the one nudge.
        """
        if self.nudged:
            return False
        if self.last_percent is None:
            return False
        if self.last_percent < resolve_compact_at_percent(settings):
            return False
        if not _has_tool_results(messages):
            return False
        self.nudged = True
        return True


def collapse_tool_results(messages, summary=None,
                          keep_recent=DEFAULT_KEEP_RECENT):
    """Collapse older tool results in ``messages``, returning a new list.

    The within-run compaction primitive for loops and the agent — the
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
