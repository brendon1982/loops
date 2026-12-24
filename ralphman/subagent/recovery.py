"""Restart recovery for subagent runs left ``running``.

The transcript is the state: a run that was executing when the process
died is resumed from its persisted rows, not failed. This module owns
the resume half of the contract; :mod:`ralphman.subagent.worker` owns
the scheduling (a recovered run re-enters the queue as a job).

The interruption guard (pathological-resume protection) is a durable
counter: every resume that finds a dangling announced tool call (the
process died mid-batch, between announce and result) repairs the shape
with interruption placeholders (the cancel-path pattern from
``ralphman.chat_engine.turn``) and increments the run's
``interruptions`` counter BEFORE the resume. A second consecutive
interruption for the same run is a crash loop, and the run is failed
instead of resumed again. The counter — not the transcript shape — is
the signal: after the first repair the last row is a placeholder, so
shape alone cannot distinguish a first from a second interruption.

The resume's workspace is resolved by the CALLER from the run record —
the run's stored ``workspace`` wins (the mandatory per-spawn scope);
only legacy rows with no stored value walk the chat-scope/ROOT_DIR
chain (the worker's ``_recovery_workspace``). The runner requires a
real directory, so the caller resolves it BEFORE calling this module.
"""

from __future__ import annotations

import logging

from .compaction import (
    SUBAGENT_INTERRUPT_RESULT,
    dangling_call_ids,
)

logger = logging.getLogger("ralphman.subagent.recovery")


def resume_subagent_run(store, run_id: str, *, workspace=None,
                        settings=None, cancel_event=None,
                        chat=None, shell=None):
    """Repair (if needed) and resume one run left ``running``.

    The repair is unconditional for any dangling shape: every
    announced-but-unanswered tool call gets an interruption
    placeholder before the resume (the goal's contract — the
    transcript is the state, and a well-formed transcript is a
    precondition of the resume). The durable ``interruptions`` counter
    decides the guard: when it says this is the run's second
    consecutive interruption, the run is failed instead of resumed.

    Returns the run's result (``failed`` when the interruption guard
    failed the run, otherwise whatever the runner returns). An unknown
    ``run_id`` or a chat whose record vanished (``KeyError``/
    ``ChatNotFoundError`` from the runner's first read) is treated as
    "nothing to recover": the run is logged at debug and ``None`` is
    returned — a vanished run must never wedge the recovery pass.
    """
    from .runner import run_subagent

    run = _safe_get(store, run_id)
    if run is None:
        return None
    transcript = store.list_subagent_messages(run_id)
    dangling = dangling_call_ids(transcript)
    if not dangling:
        # Nothing to repair: resume from the transcript as-is.
        return run_subagent(store, run_id, workspace=workspace,
                            settings=settings, cancel_event=cancel_event,
                            chat=chat, shell=shell)
    count = store.note_subagent_interruption(run_id)
    if count >= 2:
        # The durable signal: the previous resume already repaired a
        # dangling shape for this run, and the transcript is dangling
        # again — a second consecutive interruption is a crash loop.
        # Fail instead of resuming a third time.
        store.update_subagent_run_status(
            run_id, "failed",
            error="second consecutive interruption; failing instead of "
                  "resuming a third time")
        logger.warning("subagent run %s: second consecutive interruption "
                       "(%d counted); run failed", run_id, count)
        from .runner import SubagentRunResult
        return SubagentRunResult(
            status="failed", error="second consecutive interruption")
    # First interruption: repair the shape with placeholders (the
    # cancel-path pattern from ``ralphman.chat_engine.turn``) and resume
    # from the repaired transcript. The placeholder text is the
    # cancellation wording: a crash-resumed run may end as ``cancelled``
    # via the cancel path, and the model must be told never to retry.
    _persist_placeholders(store, run_id, dangling)
    return run_subagent(store, run_id, workspace=workspace,
                        settings=settings, cancel_event=cancel_event,
                        chat=chat, shell=shell)




def _safe_get(store, run_id: str):
    """``get_subagent_run`` tolerating a vanished run/chat."""
    try:
        return store.get_subagent_run(run_id)
    except Exception:  # noqa: BLE001 — nothing to recover
        logger.debug("subagent recovery: run %s is gone", run_id,
                     exc_info=True)
        return None


def _persist_placeholders(store, run_id: str, call_ids: list) -> None:
    for call_id in call_ids:
        store.append_subagent_message(run_id, "tool",
                                      SUBAGENT_INTERRUPT_RESULT,
                                      tool_call_id=call_id)
        logger.info("subagent run %s: recovery persisted interruption "
                    "placeholder for tool call %s", run_id, call_id)
