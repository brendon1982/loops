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

Crash recovery: :meth:`Scheduler.recover` (server startup)
classifies each card left in ``wip`` against liveness evidence (a
fresh scheduler heartbeat naming the card, or fresh goal events) —
cards with no evidence beyond the staleness window are moved to
``failed``, cards with evidence are left in wip and re-checked by a
deferral sweep on the poll loop. See :mod:`scheduler_recovery`.

Feature-coordinator hooks (all optional; the scheduler stays
feature-agnostic): ``eligibility(card) -> bool`` gates each todo card
after dependency gating; ``order_key(card) -> tuple`` replaces the
``(position, id)`` pick key (FIFO by feature position);
``queue_blocked() -> bool`` reports a global halt (any feature needs
attention) — when True the pick returns None without consulting the
per-card hooks; ``on_card_started`` runs inline right after the ``wip``
moves and before the loop worker starts (the coordinator creates the
feature's worktree there); ``on_card_done`` / ``on_card_failed`` run
inline on the scheduler thread right after the lifecycle move, so the
coordinator's rollup detection and attention flagging are immediate
(no polling).

The pick reads all of its inputs (todo column, dependency gating,
feature positions, halt state) from one consistent snapshot
(:meth:`~ralphman.board.BoardStore.todo_pick_snapshot`), so a
concurrent write can never make the pick observe mixed instants.

Health publishing: with a ``health_bus``, every loop pass publishes a
heartbeat (``healthy``, or ``degraded`` when the pass raised) — see
:mod:`scheduler_health` for the payload and design decisions.
"""

from __future__ import annotations

import inspect
import logging
import threading
import time

try:
    from ralphman import board as board_module
except ImportError:  # running with ralphman/ itself on sys.path (server)
    import board as board_module

#: How long the main loop sleeps between polls of the to-do column.
POLL_INTERVAL = 1.0

#: The pick snapshot the per-card hooks are consulted with. Set by
#: :meth:`Scheduler._next_todo_card` for the duration of one pick and
#: None outside it, so a hook called standalone (no pick in flight)
#: evaluates against the store directly. Hooks that accept the
#: snapshot read the pick's inputs from it (one consistent instant);
#: hooks that do not accept it are called with the snapshot as a
#: second positional argument only when they declare it.
_PICK_SNAPSHOT = None


def _hook_accepts_snapshot(hook) -> bool:
    """True when ``hook`` declares a second (snapshot) parameter.

    The scheduler passes the pick snapshot to hooks that accept it so
    they read the pick's inputs from one consistent instant; hooks
    with the original single-card signature keep being called with
    just the card (their own store reads).
    """
    try:
        sig = inspect.signature(hook)
    except (TypeError, ValueError):
        return False
    params = [p for p in sig.parameters.values()
              if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)]
    return len(params) >= 2

logger = logging.getLogger("ralphman.scheduler")


# Helpers split out for the file-size limit; re-exported.
from scheduler_publish import publish_card_moved  # noqa: F401
from scheduler_health import (  # noqa: F401
    publish_scheduler_heartbeat,
    scheduler_health_data,
)
from scheduler_lifecycle import (  # noqa: F401
    FailedResult,
    apply_result,
    notify_done,
    notify_failed,
    notify_started,
    run_in_worker,
    set_card_fields,
    stamp_inflight_card,
)
from scheduler_recovery import (  # noqa: F401
    LIVENESS_STALENESS_WINDOW,
    RECOVERY_ERROR,
    LivenessChecker,
    RecoverySweep,
    recover_wip_cards,
    sweep_deferred,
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
                 on_card_failed=None, health_bus=None,
                 queue_blocked=None, on_card_started=None):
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
        # Fires right after the ``wip`` move, before the loop worker
        # starts (the coordinator's feature-worktree hook).
        self.on_card_started = on_card_started
        # Optional global-halt hook: when it reports the queue is
        # halted (any feature needs attention), the pick returns None
        # without consulting the per-card hooks.
        self.queue_blocked = queue_blocked
        self._thread: threading.Thread | None = None
        self._worker: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._cancel_event: threading.Event | None = None
        self._current_card_id: str | None = None
        self._lock = threading.Lock()
        # Liveness-aware crash recovery (see :mod:`scheduler_recovery`):
        # the checker reads heartbeat + goal-event evidence; the sweep
        # holds the cards recover() deferred for re-check on the loop.
        self._recovery_checker = LivenessChecker(store, health_bus=health_bus)
        self._recovery_sweep = RecoverySweep(store, self._recovery_checker)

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

    @property
    def loop_busy(self) -> bool:
        """True while a goal-loop card is in flight.

        The scheduler thread is blocked in the worker join for the
        whole duration, so per-pass publishers riding this thread go
        silent while this is true — consumers (e.g. the browser
        heartbeat payload) surface it to distinguish "busy" from
        "wedged".
        """
        with self._lock:
            return self._current_card_id is not None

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
        """Liveness-aware crash recovery (server startup).

        Each card left in ``wip`` is classified against liveness
        evidence (see :mod:`scheduler_recovery`): a card with no
        evidence beyond the staleness window is moved to ``failed``
        with the canned ``RECOVERY_ERROR``; a card with evidence (or
        an undecidable absence) stays in wip and is registered for the
        deferred sweep. Returns the ids failed immediately.
        """
        return recover_wip_cards(self, self._recovery_sweep)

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
                # The deferred recovery sweep re-checks wip cards whose
                # liveness evidence may have expired (see the idle
                # branch below for the path it also runs on).
                sweep_deferred(self)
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
        """Move the in-flight card to ``failed`` (see :mod:`scheduler_lifecycle`)."""
        stamp_inflight_card(self, exc)


    def _next_todo_card(self) -> dict | None:
        """Return the lowest-position *eligible* to-do card, or None.

        A card is blocked when any of its ``depends_on`` links points
        at a card not in ``done``; blocked cards are skipped in favour
        of lower-priority eligible ones. When every todo card is
        blocked the scheduler stays idle (None).

        All pick inputs come from one consistent snapshot
        (:meth:`~ralphman.board.BoardStore.todo_pick_snapshot`): the
        todo column, the blocked set, the feature positions, and the
        global halt state are read in a single pass, so a concurrent
        write can never make the pick observe mixed instants (a stale
        feature position could otherwise rank a just-failed card
        first and re-run it).
        """
        snapshot = self.store.todo_pick_snapshot()
        todo = snapshot["cards"]
        if not todo:
            return None
        # A global halt (any feature needs attention) blocks the whole
        # queue; the per-card hooks are not consulted.
        if self._queue_blocked(snapshot):
            return None
        blocked_ids = snapshot["blocked_ids"]
        eligible = [c for c in todo if c["id"] not in blocked_ids]
        # The per-card hooks are consulted with the snapshot installed
        # (module-level, reset in ``finally``) so they read the pick's
        # inputs from one consistent instant instead of fresh
        # per-card queries.
        global _PICK_SNAPSHOT
        _PICK_SNAPSHOT = snapshot
        try:
            if self.eligibility is not None:
                eligible = [c for c in eligible if self._eligible(c)]
            if not eligible:
                return None
            # The ordering hook may reorder the pick (feature ordering
            # is FIFO by feature position); without a hook the plain
            # (position, id) pick applies.
            if self.order_key is not None:
                return min(eligible, key=self._order_key)
            return min(eligible, key=lambda c: (c["position"], c["id"]))
        finally:
            _PICK_SNAPSHOT = None

    def _queue_blocked(self, snapshot: dict) -> bool:
        """Consult the global-halt hook; a raising hook means "not halted".

        The hook is the coordinator's whole-queue gate; an exception
        from it must never crash the scheduler, so a broken hook
        degrades to the pre-hook behaviour (per-card gating only).
        """
        hook = self.queue_blocked
        if hook is None:
            return False
        try:
            return bool(hook(snapshot))
        except Exception:  # noqa: BLE001 - the scheduler must stay alive
            logger.warning("scheduler: queue_blocked hook failed; "
                           "treating the queue as not halted", exc_info=True)
            return False

    def _order_key(self, card: dict):
        """Consult the ordering hook; a raising hook falls back to position."""
        hook = self.order_key
        try:
            if _hook_accepts_snapshot(hook):
                return hook(card, _PICK_SNAPSHOT)
            return hook(card)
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
        hook = self.eligibility
        try:
            if _hook_accepts_snapshot(hook):
                return bool(hook(card, _PICK_SNAPSHOT))
            return bool(hook(card))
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
        # Coordinator hook: the feature's worktree must exist BEFORE
        # the loop worker starts reading its workspace.
        self._notify_started(card)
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

    def _apply_result(self, card_id: str, result) -> None:
        """Move the card per the engine's exit status (see :mod:`scheduler_lifecycle`)."""
        apply_result(self, card_id, result)

    def _run_in_worker(self, card: dict, cancel_event: threading.Event):
        """Run the loop runner on a worker thread (see :mod:`scheduler_lifecycle`)."""
        return run_in_worker(self, card, cancel_event)

    def _notify_started(self, card: dict) -> None:
        """Call the ``on_card_started`` hook (see :mod:`scheduler_lifecycle`)."""
        notify_started(self, card)

    def _notify_done(self, card_id: str) -> None:
        """Call the ``on_card_done`` hook (see :mod:`scheduler_lifecycle`)."""
        notify_done(self, card_id)

    def _notify_failed(self, card_id: str) -> None:
        """Call the ``on_card_failed`` hook (see :mod:`scheduler_lifecycle`)."""
        notify_failed(self, card_id)


    # -- internals -------------------------------------------------------------

    def _health_data(self) -> dict:
        """The heartbeat payload (see :mod:`scheduler_health`)."""
        return scheduler_health_data(self)

    def _set_card_fields(self, card_id: str, **fields) -> None:
        """Update lifecycle fields on a card row (see :mod:`scheduler_lifecycle`)."""
        set_card_fields(self, card_id, **fields)



class _FailedResult(FailedResult):
    """Fallback result when the loop runner raised an exception.

    Re-exported from :mod:`scheduler_lifecycle`; the alias keeps the
    private name importable from this module.
    """
