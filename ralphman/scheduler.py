#!/usr/bin/env python3
"""In-server scheduler thread: pulls to-do cards and runs the loop engine.

The scheduler is a daemon thread inside the RalphMan server process —
NOT a subprocess — so nothing can be orphaned when the server shuts
down. It runs a single loop at a time:

* poll the ``todo`` column, pick the card with the lowest ``position``;
* move it to ``wip`` (recording ``started_at``);
* run the loop engine on a worker thread the scheduler owns (with a
  per-run cancel event);
* apply the lifecycle contract: ``complete`` → ``done``;
  ``failed`` / ``stopped`` → ``failed`` (with ``finished_at``,
  ``exit_status`` and, on failure, ``error``); the scheduler then
  continues with the next to-do card.

The loop runner is injected (a callable), so tests use a fake engine
and the server wires in the real v2 loop runner.

Dependency gating: a todo card whose ``depends_on`` links point at
cards not all in ``done`` is skipped (blocked) in favour of the
lowest-position *eligible* card; when every todo card is blocked the
scheduler stays idle. A dependency landing in ``failed`` leaves its
dependents blocked — they become eligible again only when the
dependency (or a replacement card with the same id) reaches ``done``,
or the link is removed.

Crash recovery: :meth:`Scheduler.recover` (server startup) moves any
card left in ``wip`` (its loop died with the process) to ``failed``
with an explanatory error, so state never silently rots.

Feature-coordinator hooks (all optional; the scheduler stays
feature-agnostic): ``eligibility(card) -> bool`` gates each todo card
after dependency gating; ``order_key(card) -> tuple`` replaces the
``(position, id)`` pick key (FIFO by feature position);
``on_card_done`` / ``on_card_failed`` run inline on the scheduler
thread right after the lifecycle move, so the coordinator's rollup
detection and attention flagging are immediate (no polling).

Health publishing: with a ``health_bus``, every loop pass publishes a
heartbeat (``healthy``, or ``degraded`` when the pass raised) — see
:mod:`scheduler_health` for the payload and design decisions.
"""

from __future__ import annotations

import logging
import threading
import time

try:
    from ralphman import board as board_module
except ImportError:  # running with ralphman/ itself on sys.path (server)
    import board as board_module

#: How long the main loop sleeps between polls of the to-do column.
POLL_INTERVAL = 1.0

#: Error text used by :meth:`Scheduler.recover` for stale wip cards.
RECOVERY_ERROR = "loop died with server shutdown"

logger = logging.getLogger("ralphman.scheduler")


# Publish helpers split out for the file-size limit; re-exported.
from scheduler_publish import publish_card_moved  # noqa: F401
from scheduler_health import (  # noqa: F401
    publish_scheduler_heartbeat,
    scheduler_health_data,
)


class Scheduler:
    """Single-loop scheduler thread over a :class:`~ralphman.board.BoardStore`.

    ``loop_runner`` is a callable invoked as::

        loop_runner(card, cancel_event) -> result

    where ``result`` is an object with ``status`` (``complete`` /
    ``failed`` / ``stopped``) and ``error`` attributes (the
    :class:`ralphman.loop.engine.LoopResult` shape). The scheduler calls it on
    its own worker thread and waits for it to finish before moving on.
    """

    def __init__(self, store, loop_runner, poll_interval: float = POLL_INTERVAL,
                 eligibility=None, order_key=None, on_card_done=None,
                 on_card_failed=None, health_bus=None):
        self.store = store
        self.loop_runner = loop_runner
        self.poll_interval = poll_interval
        # The health bus for the per-pass heartbeat (``None`` disables
        # publishing); helpers live in :mod:`scheduler_health`.
        self.health_bus = health_bus
        # Lifecycle counters surfaced on the heartbeat payload.
        self._cards_completed = 0
        self._cards_failed = 0
        # Feature-coordinator hooks; all optional, so the
        # scheduler behaves exactly as before when none are wired.
        self.eligibility = eligibility
        self.order_key = order_key
        self.on_card_done = on_card_done
        self.on_card_failed = on_card_failed
        self._thread: threading.Thread | None = None
        self._worker: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._cancel_event: threading.Event | None = None
        self._current_card_id: str | None = None
        self._lock = threading.Lock()

    # -- lifecycle ----------------------------------------------------------

    @property
    def is_running(self) -> bool:
        """True while the scheduler thread is alive."""
        thread = self._thread
        return thread is not None and thread.is_alive()

    @property
    def current_card_id(self) -> str | None:
        """The id of the card whose loop is currently running, if any."""
        with self._lock:
            return self._current_card_id

    def start(self) -> None:
        """Start the scheduler thread. No-op when already running."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._run, name="ralphman-scheduler", daemon=True)
            self._thread.start()

    def stop(self, timeout: float = None) -> None:
        """Stop the scheduler; cancel and wait for any running loop.

        Safe to call when not running. When a loop is in flight its
        cancel event is set and the scheduler waits for the loop thread
        to finish, so no tool subprocess is orphaned.
        """
        self._stop_event.set()
        self.stop_current()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout)
        with self._lock:
            self._thread = None

    def stop_current(self) -> bool:
        """Signal the running loop's cancel event (user stop of one loop).

        The scheduler keeps running and picks the next to-do card once
        the loop observes the cancellation. Returns True when a loop
        was running.
        """
        with self._lock:
            cancel = self._cancel_event
        if cancel is None:
            return False
        cancel.set()
        return True

    # -- crash recovery -------------------------------------------------------

    def recover(self) -> list[dict]:
        """Move any card left in ``wip`` to ``failed`` (server startup).

        A card in ``wip`` at startup means its loop died with the
        previous server process; it is moved to ``failed`` with reason
        ``recovery``. Returns the list of recovered cards.
        """
        recovered = []
        for card in self.store.list_cards_by_column().get("wip", []):
            now = time.time()
            # Name the card in the log: the canned RECOVERY_ERROR text
            # alone hides the real cause (the loop died with the
            # previous process and left no per-card trace).
            logger.warning(
                "recovery: card %s was left in wip by a dead loop; "
                "moved to failed (cause unknown, canned error: %r)",
                card["id"], RECOVERY_ERROR)
            self.store.move_card(card["id"], "failed", reason="recovery",
                                 exit_status="failed", error=RECOVERY_ERROR)
            self._set_card_fields(card["id"], finished_at=now,
                                  exit_status="failed", error=RECOVERY_ERROR)
            publish_card_moved(self.store, card["id"])
            recovered.append(card["id"])
        return recovered

    # -- main loop -------------------------------------------------------------

    def _run(self) -> None:
        """The scheduler thread body: poll, run, apply lifecycle, repeat.

        Crash policy: log-and-reraise. A ``BaseException`` escaping
        the loop kills the thread — deliberately, so the death is
        visible instead of the scheduler silently limping on. Startup
        recovery (:meth:`recover`) handles the stranded wip card, so
        a restart is clean. Auto-restart is deliberately NOT done
        here (see :mod:`scheduler_health`).
        """
        try:
            while not self._stop_event.is_set():
                error = None
                try:
                    card = self._next_todo_card()
                    if card is None:
                        if self._stop_event.wait(self.poll_interval):
                            break
                        continue
                    self._run_card(card)
                except Exception as exc:
                    # A raising pass publishes ``degraded`` and the
                    # loop keeps going; the per-pass heartbeat is what
                    # makes a wedged pass detectable (the aggregator
                    # flags the silence).
                    logger.error("scheduler: loop pass raised",
                                 exc_info=True)
                    error = "%s: %s" % (type(exc).__name__, exc)
                publish_scheduler_heartbeat(
                    self, "degraded" if error is not None else "healthy",
                    error=error)
        except BaseException as exc:
            # Stamp the in-flight card first (so the board shows the
            # real cause immediately), then log the full traceback.
            # The stamp is best-effort: a broken stamp falls back to
            # the log-only path.
            try:
                self._stamp_inflight_card(exc)
            except Exception as stamp_exc:  # noqa: BLE001 - never raise
                logger.warning("could not stamp in-flight card: %s",
                               stamp_exc)
            logger.critical("scheduler thread died", exc_info=True)
            raise

    def _stamp_inflight_card(self, exc: BaseException) -> None:
        """Move the in-flight card to ``failed`` with a one-line error.

        When the scheduler thread dies while a card is in flight, this
        guard stamps the card immediately with ``"<ExcType>: <message>"``
        (one line; the full traceback stays in the critical log record),
        so the board shows the real cause right away instead of waiting
        for the next startup recovery.

        Best-effort by design: if the crash *was* a database failure
        the reporting write fails too, so the whole stamp is wrapped —
        on failure a warning is logged and the log-only path stands.
        The guard must never raise; startup recovery (:meth:`recover`)
        remains the backstop for process-level deaths.
        """
        with self._lock:
            card_id = self._current_card_id
            self._current_card_id = None
        if card_id is None:
            return
        error = "%s: %s" % (type(exc).__name__, exc)
        try:
            self.store.move_card(card_id, "failed", reason="scheduler",
                                 exit_status="failed", error=error)
            self._set_card_fields(card_id, finished_at=time.time(),
                                  exit_status="failed", error=error)
            publish_card_moved(self.store, card_id)
        except Exception as stamp_exc:  # noqa: BLE001 - never raise here
            logger.warning("could not stamp in-flight card %s: %s",
                           card_id, stamp_exc)

    def _next_todo_card(self) -> dict | None:
        """Return the lowest-position *eligible* to-do card, or None.

        A card is blocked when any of its ``depends_on`` links points
        at a card not in ``done``; blocked cards are skipped in favour
        of lower-priority eligible ones. When every todo card is
        blocked the scheduler stays idle (None).
        """
        todo = self.store.list_cards_by_column().get("todo", [])
        if not todo:
            return None
        blocked_ids = {entry["id"] for entry in self.store.blocked_cards()}
        eligible = [c for c in todo if c["id"] not in blocked_ids]
        if self.eligibility is not None:
            eligible = [c for c in eligible if self._eligible(c)]
        if not eligible:
            return None
        # The ordering hook may reorder the pick (feature ordering is
        # FIFO by feature position); without a hook the plain
        # (position, id) pick applies.
        if self.order_key is not None:
            return min(eligible, key=self._order_key)
        return min(eligible, key=lambda c: (c["position"], c["id"]))

    def _order_key(self, card: dict):
        """Consult the ordering hook; a raising hook falls back to position."""
        try:
            return self.order_key(card)
        except Exception:  # noqa: BLE001 - the scheduler must stay alive
            # The fallback stays, but a broken hook is logged
            # so the silent reorder is diagnosable.
            logger.warning("scheduler: order_key hook failed for card %s; "
                           "falling back to position",
                           card.get("id"), exc_info=True)
            return (card["position"], card["id"])

    def _eligible(self, card: dict) -> bool:
        """Consult the eligibility hook; a raising hook means "not eligible".

        The hook is the coordinator's feature-status gate; an
        exception from it must never crash the scheduler, so a broken
        hook degrades to skipping the card.
        """
        try:
            return bool(self.eligibility(card))
        except Exception:  # noqa: BLE001 - the scheduler must stay alive
            # A broken hook silently skipping cards looks like
            # "the board is flaky" — log it with the card id.
            logger.warning("scheduler: eligibility hook failed for card %s; "
                           "treating card as not eligible",
                           card.get("id"), exc_info=True)
            return False

    def _run_card(self, card: dict) -> None:
        """Move one card to wip, run its loop, apply the lifecycle rules.

        An exception escaping here propagates to the outer guard in
        :meth:`_run`, which stamps the in-flight card before logging.
        """
        card_id = card["id"]
        self.store.move_card(card_id, "wip", reason="scheduler")
        self._set_card_fields(card_id, started_at=time.time())
        publish_card_moved(self.store, card_id)
        cancel_event = threading.Event()
        with self._lock:
            self._cancel_event = cancel_event
            self._current_card_id = card_id
        try:
            result = self._run_in_worker(card, cancel_event)
        except BaseException:
            # The runner died while the card was in flight —
            # _current_card_id stays set so the guard in _run stamps
            # the card with the real error.
            logger.critical("scheduler: card %s todo->wip run crashed",
                            card_id, exc_info=True)
            raise
        finally:
            with self._lock:
                self._cancel_event = None
                # _current_card_id is deliberately NOT cleared here —
                # the crash guard in _run reads it to stamp the
                # in-flight card; it is cleared by the guard itself
                # (after the stamp) and by _apply_result on success.
        try:
            self._apply_result(card_id, result)
        except BaseException:
            # Do NOT clear the in-flight marker here: the lifecycle
            # move may have partially succeeded, but the card is still
            # in ``wip``, so the guard in _run stamps it with the real
            # error (a failed stamp is harmless — the card is already
            # failed).
            logger.critical("scheduler: card %s wip->lifecycle apply "
                            "crashed", card_id, exc_info=True)
            raise

    def _run_in_worker(self, card: dict, cancel_event: threading.Event):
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
                box["result"] = self.loop_runner(card, cancel_event)
            except BaseException as exc:  # noqa: BLE001 - reported as failure
                box["error"] = exc

        worker = threading.Thread(target=target, name="ralphman-loop",
                                  daemon=True)
        self._worker = worker
        worker.start()
        worker.join()
        self._worker = None
        if "error" in box:
            exc = box["error"]
            # Log with the card id and full traceback so the log
            # carries the context, not just the card row.
            logger.error("scheduler: loop runner raised for card %s",
                         card["id"], exc_info=exc)
            return _FailedResult("%s: %s" % (type(exc).__name__, exc))
        return box.get("result")

    def _apply_result(self, card_id: str, result) -> None:
        """Move the card per the engine's exit status.

        The in-flight marker is cleared only AFTER the lifecycle move
        succeeds — a crash before/at the move must leave the marker set
        so the guard in _run stamps the card with the real error.
        """
        status = getattr(result, "status", None)
        now = time.time()
        if status == "complete":
            self._cards_completed += 1
            self.store.move_card(card_id, "done", reason="scheduler",
                                 exit_status="complete")
            self._set_card_fields(card_id, finished_at=now,
                                  exit_status="complete", error=None)
            publish_card_moved(self.store, card_id)
            self._notify_done(card_id)
            with self._lock:
                self._current_card_id = None
        elif status == "stopped":
            self._cards_failed += 1
            self.store.move_card(card_id, "failed", reason="stop",
                                 exit_status="stopped")
            self._set_card_fields(card_id, finished_at=now,
                                  exit_status="stopped", error=None)
            publish_card_moved(self.store, card_id)
            self._notify_failed(card_id)
            with self._lock:
                self._current_card_id = None
        else:
            error = getattr(result, "error", "") or "loop failed"
            self._cards_failed += 1
            self.store.move_card(card_id, "failed", reason="scheduler",
                                 exit_status="failed", error=error)
            self._set_card_fields(card_id, finished_at=now,
                                  exit_status="failed", error=error)
            publish_card_moved(self.store, card_id)
            self._notify_failed(card_id)
            with self._lock:
                self._current_card_id = None

    def _notify_done(self, card_id: str) -> None:
        """Call the ``on_card_done`` hook (coordinator rollup).

        Runs inline on the scheduler thread after the lifecycle move;
        a raising hook is logged, never fatal.
        """
        hook = self.on_card_done
        if hook is None:
            return
        try:
            hook(self.store.get_card(card_id))
        except Exception:  # noqa: BLE001 - the scheduler must stay alive
            logger.warning("scheduler: on_card_done hook failed for card %s",
                           card_id, exc_info=True)

    def _notify_failed(self, card_id: str) -> None:
        """Call the ``on_card_failed`` hook (attention flag)."""
        hook = self.on_card_failed
        if hook is None:
            return
        try:
            hook(self.store.get_card(card_id))
        except Exception:  # noqa: BLE001 - the scheduler must stay alive
            logger.warning("scheduler: on_card_failed hook failed for card %s",
                           card_id, exc_info=True)

    # -- internals -------------------------------------------------------------

    def _health_data(self) -> dict:
        """The heartbeat payload (see :mod:`scheduler_health`)."""
        return scheduler_health_data(self)

    def _set_card_fields(self, card_id: str, **fields) -> None:
        """Update started_at/finished_at/exit_status/error on a card row.

        These lifecycle fields are not part of the public
        ``update_card`` surface, so they are written directly through
        the store's connection.
        """
        allowed = ("started_at", "finished_at", "exit_status", "error")
        sets = []
        params = []
        for name, value in fields.items():
            if name not in allowed:
                raise ValueError("Cannot set field: %s" % name)
            sets.append("%s = ?" % name)
            params.append(value)
        if not sets:
            return
        sets.append("updated = ?")
        params.append(time.time())
        params.append(card_id)
        with self.store._board() as conn:
            conn.execute("UPDATE cards SET %s WHERE id = ?" % ", ".join(sets),
                         params)


class _FailedResult:
    """Fallback result when the loop runner raised an exception."""

    def __init__(self, error: str):
        self.status = "failed"
        self.error = error
        self.iterations = 0
        self.final = ""