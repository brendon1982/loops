#!/usr/bin/env python3
"""Card-lifecycle helpers for the scheduler.

Extracted from the package facade to keep the file under the 500-line
limit (AGENTS.md). The helpers are plain functions taking the
scheduler instance as their first argument; the facade re-exports
:func:`set_card_fields` and :class:`FailedResult`, so
``from scheduler import FailedResult`` keeps working.

The cohesive area moved here:

* :func:`set_card_fields` — direct writes of the lifecycle fields
  (``started_at`` / ``finished_at`` / ``exit_status`` / ``error``)
  that are not part of the public ``update_card`` surface;
* :func:`stamp_inflight_card` — the crash guard that moves the
  in-flight card to ``failed`` with a one-line error when the
  scheduler thread dies;
* :func:`apply_result` — the lifecycle contract applied after a loop
  run (``complete`` → ``done``; ``stopped`` → ``failed``; anything
  else → ``failed`` with the halt flag set atomically);
* :func:`run_in_worker` — runs the loop runner on a dedicated worker
  thread and waits for it, converting a raising runner into a
  :class:`FailedResult`;
* :func:`notify_started` / :func:`notify_done` / :func:`notify_failed`
  — inline invocation of the coordinator hooks around the lifecycle
  moves (``on_card_started`` fires right after the ``wip`` move so the
  coordinator can create the feature's worktree before the loop runs);
* :class:`FailedResult` — the fallback result shape when the loop
  runner raised an exception.
"""

from __future__ import annotations

import logging
import threading
import time

from .publish import publish_card_moved, publish_scheduler_status

logger = logging.getLogger("ralphman.scheduler")

#: Lifecycle fields written directly through the store connection.
_CARD_FIELD_NAMES = ("started_at", "finished_at", "exit_status", "error")


def set_card_fields(scheduler, card_id: str, **fields) -> None:
    """Update started_at/finished_at/exit_status/error on a card row.

    These lifecycle fields are not part of the public
    ``update_card`` surface, so they are written directly through
    the store's connection.
    """
    sets = []
    params = []
    for name, value in fields.items():
        if name not in _CARD_FIELD_NAMES:
            raise ValueError("Cannot set field: %s" % name)
        sets.append("%s = ?" % name)
        params.append(value)
    if not sets:
        return
    sets.append("updated = ?")
    params.append(time.time())
    params.append(card_id)
    with scheduler.store._board() as conn:
        conn.execute("UPDATE cards SET %s WHERE id = ?" % ", ".join(sets),
                     params)


def stamp_inflight_card(scheduler, exc: BaseException) -> None:
    """Move the in-flight card to ``failed`` with a one-line error.

    When the scheduler thread dies while a card is in flight, this
    guard stamps the card immediately with ``"<ExcType>: <message>"``
    (one line; the full traceback stays in the critical log record),
    so the board shows the real cause right away instead of waiting
    for the next startup recovery.

    Best-effort by design: if the crash *was* a database failure
    the reporting write fails too, so the whole stamp is wrapped —
    on failure a warning is logged and the log-only path stands.
    The guard must never raise; startup recovery
    (:meth:`scheduler.Scheduler.recover`) remains the backstop for
    process-level deaths.
    """
    with scheduler._lock:
        card_id = scheduler._current_card_id
        scheduler._current_card_id = None
    if card_id is None:
        return
    error = "%s: %s" % (type(exc).__name__, exc)
    try:
        scheduler.store.move_card(card_id, "failed", reason="scheduler",
                                  exit_status="failed", error=error)
        set_card_fields(scheduler, card_id, finished_at=time.time(),
                        exit_status="failed", error=error)
        publish_card_moved(scheduler.store, card_id)
    except Exception as stamp_exc:  # noqa: BLE001 - never raise here
        logger.warning("could not stamp in-flight card %s: %s",
                       card_id, stamp_exc)


def apply_result(scheduler, card_id: str, result) -> None:
    """Move the card per the engine's exit status.

    The in-flight marker is cleared only AFTER the lifecycle move
    succeeds — a crash before/at the move must leave the marker set
    so the crash guard in ``Scheduler._run`` stamps the card with the
    real error.
    """
    status = getattr(result, "status", None)
    now = time.time()
    if status == "complete":
        scheduler._cards_completed += 1
        scheduler.store.move_card(card_id, "done", reason="scheduler",
                                  exit_status="complete")
        set_card_fields(scheduler, card_id, finished_at=now,
                        exit_status="complete", error=None)
        publish_card_moved(scheduler.store, card_id)
        scheduler._notify_done(card_id)
        with scheduler._lock:
            scheduler._current_card_id = None
        # Loop finished: push the status so the board header clears
        # the finished card immediately (after the move and marker
        # clear, so the payload reflects the terminal state).
        publish_scheduler_status(scheduler)
    elif status == "stopped":
        scheduler._cards_failed += 1
        scheduler.store.move_card(card_id, "failed", reason="stop",
                                  exit_status="stopped")
        set_card_fields(scheduler, card_id, finished_at=now,
                        exit_status="stopped", error=None)
        publish_card_moved(scheduler.store, card_id)
        scheduler._notify_failed(card_id)
        with scheduler._lock:
            scheduler._current_card_id = None
        # Loop finished: push the status so the board header clears
        # the finished card immediately.
        publish_scheduler_status(scheduler)
    else:
        error = getattr(result, "error", "") or "loop failed"
        scheduler._cards_failed += 1
        # The halt flag is set in the same transaction as the move
        # to ``failed`` (atomic failure lifecycle): no observer can
        # see "failed but flag unset", and a user move can never
        # interleave with a pending hook write.
        card = scheduler.store.get_card(card_id)
        # Every card carries a feature_id (the store requires a
        # feature parent), so the halt flag always has a feature to
        # flag; ``move_card``'s None tolerance for
        # ``flag_feature_attention`` is just its generic API default.
        feature_id = card["feature_id"]
        scheduler.store.move_card(
            card_id, "failed", reason="scheduler",
            exit_status="failed", error=error,
            flag_feature_attention=feature_id)
        set_card_fields(scheduler, card_id, finished_at=now,
                        exit_status="failed", error=error)
        publish_card_moved(scheduler.store, card_id)
        scheduler._notify_failed(card_id)
        with scheduler._lock:
            scheduler._current_card_id = None
        # Loop finished: push the status so the board header clears
        # the finished card immediately.
        publish_scheduler_status(scheduler)


def run_in_worker(scheduler, card: dict, cancel_event: threading.Event,
                  force_progress_event: threading.Event | None = None):
    """Run the loop runner on a worker thread and wait for it.

    The runner executes on a separate thread so ``stop()`` can
    cancel the loop and still join the scheduler thread promptly:
    the scheduler thread blocks on the worker, the worker observes
    the cancel event, and both finish before ``stop()`` returns.
    The worker's liveness rides on the health heartbeat.
    """
    box: dict = {}

    def target():
        try:
            box["result"] = scheduler.loop_runner(card, cancel_event,
                                                  force_progress_event)
        except BaseException as exc:  # noqa: BLE001 - reported as failure
            box["error"] = exc

    worker = threading.Thread(target=target, name="ralphman-loop",
                              daemon=True)
    scheduler._worker = worker
    worker.start()
    worker.join()
    scheduler._worker = None
    if "error" in box:
        exc = box["error"]
        # Log with the card id and full traceback so the log
        # carries the context, not just the card row.
        logger.error("scheduler: loop runner raised for card %s",
                     card["id"], exc_info=exc)
        return FailedResult("%s: %s" % (type(exc).__name__, exc))
    return box.get("result")


def notify_started(scheduler, card: dict) -> None:
    """Call the ``on_card_started`` hook (worktree creation).

    Runs inline on the scheduler thread right after the card moved to
    ``wip`` and BEFORE the loop worker starts, so the coordinator can
    create the feature's worktree before the loop reads its workspace.
    A raising hook is logged, never fatal (the hook contract).
    """
    hook = scheduler.on_card_started
    if hook is None:
        return
    try:
        hook(card)
    except Exception:  # noqa: BLE001 - the scheduler must stay alive
        logger.warning("scheduler: on_card_started hook failed for card %s",
                       card.get("id"), exc_info=True)


def notify_done(scheduler, card_id: str) -> None:
    """Call the ``on_card_done`` hook (coordinator rollup).

    Runs inline on the scheduler thread after the lifecycle move;
    a raising hook is logged, never fatal.
    """
    hook = scheduler.on_card_done
    if hook is None:
        return
    try:
        hook(scheduler.store.get_card(card_id))
    except Exception:  # noqa: BLE001 - the scheduler must stay alive
        logger.warning("scheduler: on_card_done hook failed for card %s",
                       card_id, exc_info=True)


def notify_failed(scheduler, card_id: str) -> None:
    """Call the ``on_card_failed`` hook (attention flag)."""
    hook = scheduler.on_card_failed
    if hook is None:
        return
    try:
        hook(scheduler.store.get_card(card_id))
    except Exception:  # noqa: BLE001 - the scheduler must stay alive
        logger.warning("scheduler: on_card_failed hook failed for card %s",
                       card_id, exc_info=True)


class FailedResult:
    """Fallback result when the loop runner raised an exception."""

    def __init__(self, error: str):
        self.status = "failed"
        self.error = error
        self.iterations = 0
        self.final = ""
