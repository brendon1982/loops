"""Duplicate-command detection.

This is the shared canonical copy (seeded from the v2 loop's former
vendored ``duplicates.py``);
every consumer except the frozen v1 loop uses this version.

Each tool call is mapped to a semantic key; repeated calls that produce the
same normalised result are counted, warned about, blocked, and eventually
stop the iteration.
"""

from __future__ import annotations

from dataclasses import dataclass

from tools.intent import operation_key

from .constants import DUPLICATE_BLOCK_AT, DUPLICATE_STOP_AT, DUPLICATE_WARN_AT


@dataclass
class DuplicateState:
    last_result: str
    same_count: int = 1
    blocked_count: int = 0


@dataclass(frozen=True)
class DuplicateThresholds:
    """The warn/block/stop counts of the duplicate ladder.

    The loop uses 2/3/4 (``ralph.constants``); the chat uses the same
    warn/block counts but a much higher stop count so a user who
    legitimately repeats a command is not cut off too early.
    """

    enabled: bool = True
    warn_at: int = DUPLICATE_WARN_AT
    block_at: int = DUPLICATE_BLOCK_AT
    stop_at: int = DUPLICATE_STOP_AT


# Ladder actions returned by :func:`evaluate_call`.
ACTION_RUN = "run"
ACTION_WARN = "warn"
ACTION_BLOCK = "block"
ACTION_STOP = "stop"


@dataclass
class DuplicateDecision:
    """What the ladder says about one tool call.

    ``action`` is one of :data:`ACTION_RUN`, :data:`ACTION_WARN`,
    :data:`ACTION_BLOCK` or :data:`ACTION_STOP`. ``count`` is the attempt
    number the decision was made for (same_count + blocked_count + 1 for
    blocked calls, same_count otherwise). ``warning`` / ``block_text``
    carry the exact message text the caller should append; they are None
    for :data:`ACTION_RUN`.
    """

    action: str
    count: int = 0
    warning: str | None = None
    block_text: str | None = None


def evaluate_call(state: DuplicateState | None, *,
                  thresholds: DuplicateThresholds | None = None) -> DuplicateDecision:
    """Pure duplicate-ladder decision for one tool call.

    ``state`` is the call's :class:`DuplicateState` from the caller's
    per-key map, or None when the key was never seen. The function has no
    side effects: it never mutates ``state``, logs, prints, or touches
    the iteration loop. Callers apply the decision (execute, append the
    warning/block text, inject the reflection, stop) themselves.

    When ``thresholds.enabled`` is False the ladder is off entirely:
    every call returns ``run``, regardless of state.

    Ladder (with the default 2/3/4 thresholds):

    * no state, or the last result differs -> ``run``
    * same result ``warn_at`` times -> ``warn`` (execute, append warning)
    * same result ``block_at`` times -> ``block`` (do not execute)
    * attempts reach ``stop_at`` -> ``stop`` (block, then end the run)
    """
    if thresholds is None:
        thresholds = DuplicateThresholds()
    if not thresholds.enabled:
        return DuplicateDecision(ACTION_RUN)
    if state is None:
        return DuplicateDecision(ACTION_RUN)
    attempts = state.same_count + state.blocked_count + 1
    # The warn check fires on the count the call will have AFTER it runs
    # (the loop increments ``same_count`` post-execution and compares to
    # ``warn_at``), so compare ``same_count + 1`` here.
    if state.same_count + 1 == thresholds.warn_at:
        warning = (
            "\nwarning: this command and result have now "
            f"occurred {state.same_count + 1} times."
        )
        return DuplicateDecision(ACTION_WARN, count=state.same_count + 1,
                                 warning=warning)
    if state.same_count >= thresholds.block_at - 1:
        block_text = (
            "error: duplicate command blocked\n"
            f"This command has produced the same result "
            f"{state.same_count} times and was not run again.\n"
        )
        if attempts >= thresholds.stop_at:
            return DuplicateDecision(ACTION_STOP, count=attempts,
                                     block_text=block_text)
        return DuplicateDecision(ACTION_BLOCK, count=attempts,
                                 block_text=block_text)
    return DuplicateDecision(ACTION_RUN)


def command_key(name: str, arguments: dict,
                shell_kind: str = "cmd") -> str | None:
    """Duplicate-detection key for one tool call.

    `run_command` uses the semantic intent signature, so commands that
    differ in text but touch the same target collapse to one intent. The
    structured file tools use an exact hash of the canonical arguments,
    so distinct operations (different line ranges, content, or edit
    hunks) are never treated as duplicates of each other.

    Returns ``None`` for tools exempt from the ladder (see
    ``tools/intent.py::_LADDER_EXEMPT_TOOLS``): the caller must skip
    duplicate bookkeeping for those.

    ``shell_kind`` selects the shell parser for ``run_command`` keys
    (``posix``/``powershell`` use Tree-sitter; ``cmd`` uses the
    text-based parser).
    """
    return operation_key(name, arguments, shell_kind=shell_kind)
