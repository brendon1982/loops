"""Run context, statuses, and terminal transitions for the runner.

Extracted from :mod:`ralphman.subagent.runner` (the per-run wiring the
loop helpers receive, the terminal-status vocabulary, and the three
terminal transitions) so the iteration loop and its helpers stay in one
cohesive module. Every symbol is re-exported from ``runner``; the
private names are internal to the runner package.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field

from shared.context_overflow import (
    SUBAGENT_CONTEXT_OVERFLOW_ERROR,
    over_budget,
)
from shared.context_pressure import (
    NudgeDecision,
    is_context_exceeded,
    nudge_text,
    prompt_tokens,
)

from .compaction import SUBAGENT_INTERRUPT_RESULT, dangling_call_ids
from .prompt import split_brief
from .settings import SubagentSettings

logger = logging.getLogger("ralphman.subagent.runner")

#: The run statuses the runner writes (the store's terminal
#: vocabulary; ``running`` is only ever the pre-run state).
STATUS_COMPLETE = "complete"
STATUS_FAILED = "failed"
STATUS_CANCELLED = "cancelled"

#: The user message that starts a fresh run, appended after the task.
_BEGIN_MESSAGE = (
    "Begin the task described above. Use the tools for every action; "
    "file your outcome with subagent_report when you are done."
)


@dataclass
class SubagentRunResult:
    """Outcome of one ``run_subagent`` call."""

    status: str
    iterations: int = 0
    error: str = ""
    report: dict | None = None
    tokens_in: int = 0
    tokens_out: int = 0


@dataclass
class _RunContext:
    """The per-run wiring the helpers receive.

    ``chat`` is the injected model client (set by ``run_subagent``);
    ``report``/``stuck`` are the batch-lifetime signals the tool
    branches set for the loop to observe after the batch lands.
    """

    store: object
    run_id: str
    settings: SubagentSettings
    workspace: str
    cancel_event: threading.Event
    shell: list = field(default_factory=list)
    shell_kind: str = "cmd"
    chat: object = None
    compact_fn: object = None
    report: dict | None = None
    stuck: str = ""
    token_total: dict | None = None
    iterations: int = 0
    #: Run-lifetime duplicate-ladder state, keyed by ``command_key``
    #: (the loop's per-iteration map cannot work here: a subagent's
    #: repeated reads arrive one-per-iteration).
    duplicate_states: dict = field(default_factory=dict)
    #: Run-lifetime context-pressure nudge state. One
    #: ``shared.context_pressure.NudgeDecision`` per RUN (not per
    #: iteration): a subagent run is one continuous task, so the
    #: "at most once" guard spans the run and is re-armed by a
    #: successful compact (the loop engine's re-arm pattern).
    nudge: object = None
    #: The API-view length at the last usable usage observation — the
    #: context-overflow estimate's marker (see
    #: :mod:`shared.context_overflow`). The view is rebuilt from the
    #: transcript every iteration, so the marker is the view length
    #: at the observation; a successful compact drops the anchor and
    #: the estimate is skipped until the next usable observation.
    observed_len: int | None = None

    def cancelled(self) -> bool:
        return self.cancel_event.is_set()


def _persist_pairs(store, run_id: str,
                   pairs: list[tuple[str, str]]) -> None:
    """Persist ``(call_id, result)`` tool-result rows, oldest first."""
    for call_id, result in pairs:
        store.append_subagent_message(run_id, "tool", result,
                                      tool_call_id=call_id)


def _announced_without_result(store, run_id: str) -> list:
    return dangling_call_ids(store.list_subagent_messages(run_id))


# -- context-overflow guard (pre-flight + reactive catch) -----------------------


def _preflight_overflow(run_id: str, context: _RunContext,
                        api_messages: list) -> dict | None:
    """The run's pre-flight check; a ``stop`` outcome when over budget.

    Never sends a request that provably crosses the hard budget cliff
    (``context_window - max_tokens``; see
    :mod:`shared.context_overflow`). Over budget the run ends failed
    with the overflow error (the digest carries it to the parent chat)
    and no model call is made. Skipped without a usable anchor — the
    reactive catch in :func:`_call_model` covers that case.
    """
    if over_budget(context.nudge.last_prompt_tokens, api_messages,
                   context.observed_len,
                   context.settings.context_window,
                   context.settings.max_tokens):
        logger.warning(
            "subagent run %s: pre-flight context overflow — stopping "
            "the run without sending the request", run_id)
        return {"status": "stop",
                "error": SUBAGENT_CONTEXT_OVERFLOW_ERROR}
    return None


def _call_model(run_id: str, context: _RunContext, api_messages: list):
    """One model call with the reactive catch and the estimate re-anchor.

    A provider context-exceeded 400 the estimate missed becomes
    ``None`` — the caller turns it into the same legible run failure;
    every other error propagates to the run's top-level handler (the
    run must never raise, but the error must not be mislabelled as an
    overflow). A usable usage observation moves the overflow estimate's
    marker (``context.observed_len``) to the current view and feeds the
    nudge state machine (skip-don't-zero: unusable usage leaves the
    last known count unchanged).
    """
    try:
        message = context.chat(api_messages)
    except Exception as exc:
        if not is_context_exceeded(exc):
            raise
        logger.warning(
            "subagent run %s: provider rejected the request as "
            "context-exceeded", run_id, exc_info=True)
        return None
    usage = message.get("usage")
    context.nudge.observe(usage)
    if prompt_tokens(usage) is not None:
        context.observed_len = len(api_messages)
    return message


# -- terminal transitions -------------------------------------------------------


def _finish(store, run_id: str, context: _RunContext, status: str,
            error: str = "", report: dict | None = None
            ) -> SubagentRunResult:
    """One terminal transition with the cumulative tallies."""
    token_total = context.token_total or {}
    result = SubagentRunResult(
        status=status, iterations=context.iterations, error=error,
        report=report,
        tokens_in=int(token_total.get("prompt_max") or 0),
        tokens_out=int(token_total.get("completion") or 0))
    store.finish_subagent_run(
        run_id, status, report=report,
        iterations=context.iterations,
        tokens_in=result.tokens_in, tokens_out=result.tokens_out,
        error=error or None)
    logger.info("subagent run %s finished: %s%s", run_id, status,
                "" if not error else " (%s)" % error)
    return result


def _cancel(store, run_id: str, context: _RunContext,
            outcome: dict) -> SubagentRunResult:
    """The cancelled transition: placeholders first, then the status."""
    interrupted = outcome.get("interrupted_ids")
    if interrupted is None:
        interrupted = _announced_without_result(store, run_id)
    for call_id in interrupted:
        store.append_subagent_message(
            run_id, "tool", SUBAGENT_INTERRUPT_RESULT,
            tool_call_id=call_id)
        logger.info("subagent run %s: persisted cancellation placeholder "
                    "for tool call %s", run_id, call_id)
    return _finish(store, run_id, context, STATUS_CANCELLED,
                   error="cancelled by the caller")


# -- fresh-run seeding ------------------------------------------------------------


def _append_task_message(store, run_id: str, brief: str) -> None:
    """Seed a fresh run's first user turn: the task plus the begin line."""
    _context_text, task = split_brief(brief)
    content = task or "(no task section was provided in the brief)"
    store.append_subagent_message(run_id, "user", content)
    store.append_subagent_message(run_id, "user", _BEGIN_MESSAGE)
