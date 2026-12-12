#!/usr/bin/env python3
"""In-server scheduler thread: pulls to-do cards and runs the loop engine.

The scheduler is a daemon thread inside the RalphMan server process —
NOT a subprocess — so nothing can be orphaned when the server shuts
down. It runs a single loop at a time:

* poll the ``todo`` column, pick the card with the lowest ``position``;
* move it to ``wip`` (recording ``started_at``);
* run the loop engine in the scheduler's control (a worker thread the
  scheduler owns, with a per-run cancel event);
* apply the lifecycle contract:
  - engine status ``complete`` → card moves to ``done``
    (``finished_at``, ``exit_status='complete'``);
  - engine status ``failed``   → card moves to ``failed``
    (``finished_at``, ``exit_status='failed'``, ``error``);
  - engine status ``stopped``  → card moves to ``failed``
    (``finished_at``, ``exit_status='stopped'``); the scheduler then
    continues with the next to-do card.

The loop runner is injected (a callable), so tests use a fake engine
and the server wires in the real v2 loop runner.

Dependency gating: when scanning the ``todo`` column, a card whose
``depends_on`` links point at cards that are not all in ``done`` is
skipped (blocked); the scheduler picks the lowest-position *eligible*
card instead. When every todo card is blocked the scheduler stays idle
(no card runs, no history is written). Blocked state is visible via
:meth:`BoardStore.blocked_cards` and the ``/api/scheduler/status``
endpoint.

Failure propagation rule: if a dependency lands in ``failed``, its
dependents simply stay blocked — the scheduler never moves a dependent
automatically when its dependency fails. The dependent becomes
eligible again only when the dependency (or a replacement card with
the same id) reaches ``done``, or the link is removed.

Crash recovery: :meth:`Scheduler.recover` is called at server startup
and moves any card left in ``wip`` (its loop died with the process) to
``failed`` with an explanatory error, so state never silently rots.

Feature-coordinator hooks (goal 14): the scheduler exposes three
injection points the feature coordinator (:mod:`ralphman.coordinator`)
uses without the scheduler knowing about features:

* ``eligibility`` — an optional ``(card) -> bool`` hook consulted for
  every todo card after dependency gating; a card the hook rejects is
  skipped (the coordinator uses it for feature-status gating);
* ``order_key`` — an optional ``(card) -> tuple`` hook replacing the
  ``(position, id)`` pick key (the coordinator uses it for FIFO by
  feature position);
* ``on_card_done(card)`` / ``on_card_failed(card)`` — called inline on
  the scheduler thread right after the lifecycle move, so the
  coordinator's rollup detection and attention flagging are immediate
  (no polling). Because the hooks run on the scheduler thread, a
  pipeline run triggered from ``on_card_done`` executes while no goal
  loop is in flight — the single-worker constraint holds.
"""

from __future__ import annotations

import logging
import threading
import time

try:
    from ralphman import board as board_module
except ImportError:  # running with ralphman/ itself on sys.path (server)
    import board as board_module

try:
    import events_log
except ImportError:  # running with ralphman/ itself on sys.path (server)
    events_log = None

#: How long the main loop sleeps between polls of the to-do column.
POLL_INTERVAL = 1.0

#: Error text used by :meth:`Scheduler.recover` for stale wip cards.
RECOVERY_ERROR = "loop died with server shutdown"

logger = logging.getLogger("ralphman.scheduler")


def publish_card_moved(store, card_id: str) -> None:
    """Publish ``card_moved`` on the board channel for one lifecycle move.

    Every scheduler lifecycle move goes through this helper so no call
    site can forget the publish. The payload shape matches the API
    layer's ``card_moved`` event (``board_api/cards.py``: ``{"card": ...}``
    with the full card record), so the existing client handler works
    unchanged.

    Best-effort (same discipline as ``board_api._common``'s publish
    helpers): a publish failure is swallowed so it can never kill the
    scheduler loop.
    """
    if events_log is None:
        return
    try:
        card = store.get_card(card_id)
        events_log.publish(events_log.BOARD_CHANNEL, "card_moved",
                           {"card": card})
    except Exception:  # noqa: BLE001 - publishing is best-effort
        pass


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
                 on_card_failed=None):
        self.store = store
        self.loop_runner = loop_runner
        self.poll_interval = poll_interval
        # Feature-coordinator hooks (goal 14); all optional, so the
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
        to finish before returning, so no tool subprocess is orphaned.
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

        The scheduler itself keeps running and picks the next to-do card
        once the loop observes the cancellation. Returns True when a
        loop was running.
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
        previous server process. The card is moved to ``failed`` with
        reason ``recovery`` and an explanatory error. Returns the list
        of recovered cards.
        """
        recovered = []
        for card in self.store.list_cards_by_column().get("wip", []):
            now = time.time()
            # Goal 76: the canned RECOVERY_ERROR text alone hides the
            # real cause (the loop died with the previous process and
            # left no per-card trace). Log a warning naming the card so
            # the operator can correlate with the server log; the real
            # cause of future crashes is recorded by the goal 75/76
            # crash logging.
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

        Crash policy (goal 76): log-and-reraise. An exception escaping
        the loop kills the thread — deliberately, so the death is
        visible (the critical record below plus the goal 75 excepthook)
        instead of the scheduler silently limping on. Startup recovery
        (:meth:`recover`) already handles the stranded wip card, so a
        restart is clean. Auto-restart of the loop is future work and
        deliberately NOT done here.
        """
        try:
            while not self._stop_event.is_set():
                card = self._next_todo_card()
                if card is None:
                    if self._stop_event.wait(self.poll_interval):
                        break
                    continue
                self._run_card(card)
        except BaseException as exc:
            # Goal 78: the card gets the one-line summary, the log gets
            # the full traceback. Stamp the in-flight card first (so the
            # board shows the real cause immediately), then log. The
            # stamp is best-effort by contract, but the guard itself
            # must never raise — a broken stamp falls back to the
            # log-only path.
            try:
                self._stamp_inflight_card(exc)
            except Exception as stamp_exc:  # noqa: BLE001 - never raise
                logger.warning("could not stamp in-flight card: %s",
                               stamp_exc)
            logger.critical("scheduler thread died", exc_info=True)
            raise

    def _stamp_inflight_card(self, exc: BaseException) -> None:
        """Move the in-flight card to ``failed`` with a one-line error.

        Goal 78: when the scheduler thread dies while a card is in
        flight, the card used to be stranded in ``wip`` with no record
        of what killed the loop — the only evidence was the canned
        startup-recovery stamp on the *next* server start. This guard
        stamps the card immediately with ``"<ExcType>: <message>"``
        (one line, never a traceback — the full traceback stays in the
        critical log record).

        Best-effort by design: if the crash *was* a database failure
        (corruption, locked db, disk full) the reporting write fails
        too, so the whole stamp is wrapped — on failure a warning is
        logged and the log-only path stands. The guard must never
        raise. Startup recovery (:meth:`recover`) remains the backstop
        for process-level deaths where no in-process handler can run.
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
        at a card that is not in ``done``; blocked cards are skipped in
        favour of lower-priority eligible ones. When every todo card is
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
        # The ordering hook (goal 14) may reorder the pick: feature
        # ordering is FIFO by feature position, so the scheduler asks
        # the hook for the sort key instead of using the raw card
        # position. Without a hook the plain (position, id) pick applies.
        if self.order_key is not None:
            return min(eligible, key=self._order_key)
        return min(eligible, key=lambda c: (c["position"], c["id"]))

    def _order_key(self, card: dict):
        """Consult the ordering hook; a raising hook falls back to position."""
        try:
            return self.order_key(card)
        except Exception:  # noqa: BLE001 - the scheduler must stay alive
            # Goal 77: the fallback stays, but a broken hook is logged
            # so the silent reorder is diagnosable.
            logger.warning("scheduler: order_key hook failed for card %s; "
                           "falling back to position",
                           card.get("id"), exc_info=True)
            return (card["position"], card["id"])

    def _eligible(self, card: dict) -> bool:
        """Consult the eligibility hook; a raising hook means "not eligible".

        The hook is the coordinator's feature-status gate (goal 14);
        an exception from it must never crash the scheduler, so a
        broken hook degrades to skipping the card.
        """
        try:
            return bool(self.eligibility(card))
        except Exception:  # noqa: BLE001 - the scheduler must stay alive
            # Goal 77: a broken hook silently skipping cards looks like
            # "the board is flaky" — log it with the card id.
            logger.warning("scheduler: eligibility hook failed for card %s; "
                           "treating card as not eligible",
                           card.get("id"), exc_info=True)
            return False

    def _run_card(self, card: dict) -> None:
        """Move one card to wip, run its loop, apply the lifecycle rules.

        An exception escaping here propagates to the outer guard in
        :meth:`_run` (log-and-reraise). Goal 78: the guard stamps the
        in-flight card with a one-line error summary before logging,
        so the board shows the real cause immediately; startup
        recovery (:meth:`recover`) remains the backstop for process
        deaths where no in-process handler can run.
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
            # Goal 78: the runner died while the card was in flight —
            # _current_card_id stays set so the guard in _run stamps
            # the card with the real error.
            logger.critical("scheduler: card %s todo->wip run crashed",
                            card_id, exc_info=True)
            raise
        finally:
            with self._lock:
                self._cancel_event = None
                # Goal 78: _current_card_id is deliberately NOT cleared
                # here — the crash guard in _run reads it to stamp the
                # in-flight card. It is cleared by the guard itself
                # (after the stamp) and by _apply_result on success.
        try:
            self._apply_result(card_id, result)
        except BaseException:
            # Goal 78: do NOT clear the in-flight marker here. The
            # lifecycle move may have partially succeeded, but the
            # card is still in ``wip`` (the move is the first statement
            # of every branch in _apply_result), so the guard in _run
            # stamps it with the real error — a failed stamp is
            # harmless (the card is already failed) and a successful
            # one is exactly what the board needs.
            logger.critical("scheduler: card %s wip->lifecycle apply "
                            "crashed", card_id, exc_info=True)
            raise

    def _run_in_worker(self, card: dict, cancel_event: threading.Event):
        """Run the loop runner on a worker thread and wait for it.

        The runner executes on a separate thread so that ``stop()`` can
        cancel the loop and still join the scheduler thread promptly:
        the scheduler thread blocks on the worker, the worker observes
        the cancel event, and both finish before ``stop()`` returns.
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
            # Goal 76: the error text used to live only on the card row;
            # log it with the card id and full traceback so the log
            # carries the context, not just the board.
            logger.error("scheduler: loop runner raised for card %s",
                         card["id"], exc_info=exc)
            return _FailedResult("%s: %s" % (type(exc).__name__, exc))
        return box.get("result")

    def _apply_result(self, card_id: str, result) -> None:
        """Move the card per the engine's exit status."""
        status = getattr(result, "status", None)
        now = time.time()
        # Goal 78: the lifecycle move resolves the card. The in-flight
        # marker is cleared only AFTER the move succeeds — a crash
        # before/at the move must leave the marker set so the guard in
        # _run stamps the card with the real error instead of leaving
        # it stranded in wip.
        if status == "complete":
            self.store.move_card(card_id, "done", reason="scheduler",
                                 exit_status="complete")
            self._set_card_fields(card_id, finished_at=now,
                                  exit_status="complete", error=None)
            publish_card_moved(self.store, card_id)
            self._notify_done(card_id)
            with self._lock:
                self._current_card_id = None
        elif status == "stopped":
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
            self.store.move_card(card_id, "failed", reason="scheduler",
                                 exit_status="failed", error=error)
            self._set_card_fields(card_id, finished_at=now,
                                  exit_status="failed", error=error)
            publish_card_moved(self.store, card_id)
            self._notify_failed(card_id)
            with self._lock:
                self._current_card_id = None

    def _notify_done(self, card_id: str) -> None:
        """Call the ``on_card_done`` hook (coordinator rollup, goal 14).

        Runs inline on the scheduler thread after the lifecycle move;
        a raising hook is logged away so the scheduler never dies.
        """
        hook = self.on_card_done
        if hook is None:
            return
        try:
            hook(self.store.get_card(card_id))
        except Exception:  # noqa: BLE001 - the scheduler must stay alive
            pass

    def _notify_failed(self, card_id: str) -> None:
        """Call the ``on_card_failed`` hook (attention flag, goal 14)."""
        hook = self.on_card_failed
        if hook is None:
            return
        try:
            hook(self.store.get_card(card_id))
        except Exception:  # noqa: BLE001 - the scheduler must stay alive
            pass

    # -- internals -------------------------------------------------------------

    def _set_card_fields(self, card_id: str, **fields) -> None:
        """Update started_at/finished_at/exit_status/error on a card row.

        These lifecycle timestamps are not part of the public
        ``update_card`` surface (title/description only), so the
        scheduler writes them directly through the store's connection.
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