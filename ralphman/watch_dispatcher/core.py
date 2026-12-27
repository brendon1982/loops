"""The watch dispatcher: evaluate, fire, serialize per chat.

The consumer side of the watch machinery. When a board event lands,
pending ``watch_subscriptions`` rows whose condition is now
satisfied must fire: the notification is delivered to the target chat
as a tool-result message pair, serialized against any turn already in
flight.

Design (settled per the goal)
-----------------------------

* **Dedicated consumer thread** fed by the durable queue
  (:mod:`events_log`): the thread reads the durable topics
  (``goal.transition``, ``feature.transition``, ``goal.iteration``
  and the durable ``board`` channel) and evaluates the pending
  subscriptions the event touches. The coordinator's housekeeping
  sweep (:meth:`WatchDispatcher.sweep`, called from the coordinator's
  ``_run`` loop) is the backstop for transitions that bypassed the
  hooks (manual DB moves, direct store writes).
* **Authoritative-state rule**: the evaluator always re-reads the
  current state from the DB (the card's column, the feature's status)
  before firing — never trusts the event payload alone. This keeps
  firing correct under at-least-once delivery and duplicate/lost
  events. Firing is idempotent: a subscription already ``fired`` is
  skipped (the fire itself is one conditional UPDATE).
* **Firing**: mark the subscription ``fired`` (with ``fired_at``),
  then deliver a notification to the target chat: the real ``tool``-
  role result (bounded content: the final record plus a few history
  rows) appended against the **original call_id** of the parked
  turn's dangling watch call (watch parking — no synthetic assistant copy,
  no fresh call_id). Delivery then requests a resume turn through the
  resume entry point (:func:`chat_api.resume_chat_turn`).
* **Per-chat serialization**: when the chat has a turn in flight the
  notification waits in a per-chat pending queue and is delivered when
  the turn completes (``turns.TurnManager.on_complete``).
  ``TurnBusyError`` becomes a queue instead of a rejection.
* **Coalescing**: multiple satisfied subscriptions for the same
  chat+target produce one notification per subscription (no storms);
  when several goals of one feature finish together, each subscription
  still fires exactly once.
* **Failure handling**: a chat deleted between fire and delivery
  expires the subscription and the notification is dropped silently
  (logged).
* **Delivery replay**: a subscription marked ``fired`` by a
  process that died before the tool result reached the chat store is
  delivered exactly once by the restarted process
  (:meth:`WatchDispatcher._deliver_fired`, run at startup and by the
  housekeeping sweep). The verdict is a record, not a snapshot: the
  subscription's ``delivered_at`` marker (set when the result is
  appended) decides, and while the marker is not yet set the whole
  chat message array is scanned for the result answering the
  subscription's watch ``call_id`` (position-independent — later
  messages never change the verdict). The fire stays idempotent — the
  replay only ever re-delivers, never re-fires.

The former single-module ``ralphman/watch_dispatcher.py`` was split into
focused submodules (no file exceeds ~500 lines):

* :mod:`ralphman.watch_dispatcher._common` — the shared constants and
  the dual-import bootstrap;
* :mod:`ralphman.watch_dispatcher.evaluation` — the
  :class:`~ralphman.watch_dispatcher.evaluation.EvaluationMixin`
  (authoritative-state condition checks, the idempotent fire, the
  sweep backstop);
* :mod:`ralphman.watch_dispatcher.iteration_eval` — the
  :class:`~ralphman.watch_dispatcher.iteration_eval.IterationEvaluationMixin`
  (the ``goal.iteration`` edge condition: goal + parent-feature
  fires);
* :mod:`ralphman.watch_dispatcher.delivery` — the
  :class:`~ralphman.watch_dispatcher.delivery.DeliveryMixin`
  (per-chat notification serialization);
* :mod:`ralphman.watch_dispatcher.delivery_drain` — the
  :class:`~ralphman.watch_dispatcher.delivery_drain.DrainMixin`
  (draining the per-chat pending notification queues);
* :mod:`ralphman.watch_dispatcher.replay` — the
  :class:`~ralphman.watch_dispatcher.replay.ReplayMixin`
  (the delivery replay and its recorded-delivery verdict);
* :mod:`ralphman.watch_dispatcher.core` — the :class:`WatchDispatcher`
  class itself (lifecycle, the durable-queue hook path).

This ``__init__`` re-exports the public API so every existing
``from ralphman import watch_dispatcher`` / ``import watch_dispatcher``
consumer keeps working unchanged.
"""

from __future__ import annotations

import logging

from ._common import (
    CONSUMER_NAME,
    POLL_INTERVAL,
    STOP_GRACE_TIMEOUT,
    contract,
    events_log,
    turn_manager_module,
    watch_support,
)
from shared.clock import RealClock

from .delivery import DeliveryMixin
from .delivery_drain import DrainMixin
from .evaluation import EvaluationMixin
from .iteration_eval import IterationEvaluationMixin
from .replay import ReplayMixin

try:
    from ralphman.consumers import FAILED, HANDLED, IGNORED, consume_rows
except ImportError:  # running with ralphman/ itself on sys.path (server)
    from consumers import FAILED, HANDLED, IGNORED, consume_rows

try:
    from ralphman.threaded_service import ThreadedService
except ImportError:  # running with ralphman/ itself on sys.path (server)
    import os as _os
    _os_sys_path = _os.path.dirname(_os.path.dirname(
        _os.path.abspath(__file__)))
    import sys as _sys
    _sys.path.insert(0, _os_sys_path)
    # Import through the SAME package name the primary path uses, so
    # the base class (and the liveness registry it feeds) is one module
    # object even when both import styles meet in one process.
    from ralphman.threaded_service import ThreadedService

logger = logging.getLogger("ralphman.watch-dispatcher")


def _resolve_publish():
    """The process-wide SSE publish callable (``events.bus.publish``).

    ``events`` is a stdlib-only module; both import styles
    (``ralphman`` on the path and ``ralphman/`` itself on the path)
    resolve the same publish seam the turn engine uses for
    ``watch_parked``. Idempotent: repeated calls just re-hit the
    (cheap, cached) module import.
    """
    try:
        import events as event_bus_module
    except ImportError:  # pragma: no cover - the fallback
        import os as _os
        import sys as _sys
        _sys.path.insert(0, _os.path.dirname(_os.path.dirname(
            _os.path.abspath(__file__))))
        import events as event_bus_module
    return event_bus_module.bus.publish


class WatchDispatcher(ThreadedService, EvaluationMixin,
                      IterationEvaluationMixin, DeliveryMixin,
                      DrainMixin, ReplayMixin):
    """Evaluates pending watch subscriptions and fires them per chat.

    ``board_store`` is the :class:`board.BoardStore` (the authoritative
    state reads and the subscription queries); ``chat_store`` the
    :class:`chats.ChatStore` (the notification message pair);
    ``event_log`` the durable :class:`events_log.EventLog` (the queue
    the consumer thread reads). ``turn_manager`` and ``resume_fn`` are
    injectable seams for tests: ``resume_fn(chat_id)`` is the resume entry point
    entry point that runs the resume turn (default
    ``chat_api.resume_chat_turn``).
    """

    def __init__(self, board_store, chat_store, event_log=None,
                 turn_manager=None, resume_fn=None, emit_fn=None,
                 poll_interval: float = POLL_INTERVAL,
                 health_bus=None, clock=None):
        ThreadedService.__init__(
            self, name="ralphman-watch-dispatcher",
            poll_interval=poll_interval, abandon_log="watch dispatcher",
            health_bus=health_bus)
        # The timing seam (see ``_spawn_wait_drain`` in
        # ``delivery_drain.py``): ``clock.now()`` / ``clock.sleep()`` drive
        # the wait-for-worker-exit poll loop. ``RealClock`` by default
        # so existing callers need no change; tests inject a fake.
        self.clock = clock if clock is not None else RealClock()
        self.store = board_store
        self.chat_store = chat_store
        self.event_log = event_log
        # Resolved lazily (property): ``turns.manager`` is a module-level
        # singleton that tests may replace, and the module may be
        # imported twice under different names (``chat_support.turns``
        # vs ``ralphman.chat_support.turns``) — binding the object at
        # construction time would pin the wrong manager.
        self._turn_manager = turn_manager
        self._resume_fn = resume_fn
        # The chat-channel publish seam (see ``_emit_resumed`` in
        # ``delivery.py``): ``emit_fn(chat_id, event_type, payload)``.
        # ``None`` resolves lazily to the process-wide SSE bus.
        self._emit_fn = emit_fn
        # Per-chat pending notification queues (serialization):
        # a notification whose chat has a turn in flight waits here and
        # is delivered when the turn completes.
        self._pending: dict[str, list] = {}
        # The drain state (``_draining`` / ``_drain_wait`` /
        # ``_drain_threads``) is owned by ``DrainMixin`` (see
        # ``delivery_drain.py``); the comments there describe each.
        self.init_drain_state()
        # Chats with a completion hook registered (the hook delivers
        # queued notifications when the chat's turn ends). Keyed by
        # chat id, not turn id: the hook must be registered *before*
        # the turn starts, so the turn object does not exist yet at
        # registration time.
        self._hooked: set = set()
        # Health bookkeeping: the last event this dispatcher processed
        # and how many rows the most recent pass acked. Cheap
        # in-memory counters read by the heartbeat payload.
        self._last_processed_seq: int | None = None
        self._last_pass_acked = 0

    # -- lifecycle ----------------------------------------------------------

    @property
    def turn_manager(self):
        """The turn manager, resolved lazily (see ``__init__``)."""
        if self._turn_manager is None:
            self._turn_manager = turn_manager_module.manager
        return self._turn_manager

    @property
    def emit_fn(self):
        """The chat-channel publish seam, resolved lazily.

        ``None`` (never injected) means production: publish onto the
        process-wide SSE bus — the same channel ``watch_parked`` rides
        (``events.bus.publish`` binds ``chatId`` on the envelope).
        Tests inject a recorder instead of the global bus.
        """
        if self._emit_fn is None:
            # Resolved outside any lock: the import touches
            # ``sys.meta_path``, which ``logging``'s handler lock
            # inverts on Windows. ``_resolve_publish`` is
            # idempotent and assignment is atomic, so a double resolve
            # only repeats the import.
            self._emit_fn = _resolve_publish()
        return self._emit_fn


    def _work_once(self) -> None:
        """The thread body: poll the durable queue, evaluate."""
        self.consume_once()

    def stop(self, timeout: float = STOP_GRACE_TIMEOUT) -> None:
        """Stop the consumer thread. Safe to call when not running.

        The join is bounded: a thread still alive after the
        grace period is abandoned (logged) — shutdown must never block
        on a consumer that ignores its stop event.
        """
        ThreadedService.stop(self, timeout)
        # Bounded-join the wait-drain threads too: they write to the
        # injected chat store, which the caller closes right after
        # ``stop()`` returns.
        self._join_drain_threads(timeout)

    def _on_starting(self) -> None:
        """Delivery replay, under the lock before the thread spawns.

        A subscription fired by the previous process but never delivered
        (the pair never reached the chat store) is delivered exactly once
        before the consumer thread starts polling. The replay is
        best-effort: a failure must never block the start.
        """
        try:
            self._deliver_fired()
        except Exception:  # noqa: BLE001 - the replay is best-effort
            pass

    # -- the hook path: consume the durable queue ----------------------------

    def consume_once(self) -> int:
        """Read the durable queue and evaluate every relevant event.

        Returns the number of events acked. The cursor advances per row
        under the ack contract (:mod:`consumer_loop`): a row
        whose evaluation fails is retried on the next pass and
        dead-lettered past the retry bound (firing stays idempotent).
        """
        log = self._log()
        rows = log.read_events(CONSUMER_NAME)
        if not rows:
            return 0
        acked = consume_rows(log, CONSUMER_NAME, rows, self._evaluate_event)
        # Health bookkeeping: how many rows the most recent pass acked.
        self._last_pass_acked = acked
        return acked

    def _evaluate_event(self, row: dict) -> str:
        """Evaluate one durable log row against the pending subscriptions.

        Returns the outcome: ``handled`` (a target was
        evaluated), ``ignored`` (the row is not this dispatcher's
        business), or ``failed`` (the evaluation raised — the loop
        retries the row). The payload is only a hint about which targets
        to look at — the authoritative state is always re-read from the
        DB before firing (the goal's authoritative-state rule). The
        event type comes from the durable row's ``type``;
        the payload stamp is the fallback for pre-migration rows.

        A card event that left the card in ``failed`` additionally
        evaluates the card's parent feature eagerly (a failed goal is
        the feature-watch's attention moment, and the failure should
        not wait for the sweep backstop). That extra evaluation is
        best-effort: its failures degrade to a debug log and never
        change this row's outcome — the goal evaluation that already
        ran for the same event must not be broken by it.
        """
        # ``row.get`` cannot raise on the log's own row shape, but the
        # read stays inside the guarded region anyway: nothing in the
        # handler may raise outside a protected region (the consumer
        # loop turns any escape into a retry, but a guarded handler is
        # the contract).
        try:
            channel = row.get("channel")
            if channel == events_log.BOARD_CHANNEL:
                # Decode through the contract — a shape
                # violation raises (logged with the row's ids) and the
                # consumer loop turns it into a retry/dead-letter.
                event_type = contract.board_event_type(row)
                if contract.is_card_event(event_type):
                    card_id = contract.decode_board_card_id(row)
                    self.evaluate_goal(card_id)
                    self._evaluate_failed_card_feature(row, card_id)
                    self._last_processed_seq = row.get("seq")
                    return HANDLED
                if contract.is_feature_event(event_type):
                    self.evaluate_feature(
                        contract.decode_board_feature_id(row))
                    self._last_processed_seq = row.get("seq")
                    return HANDLED
                return IGNORED
            if channel == events_log.GOAL_TRANSITION_TOPIC:
                card_id = contract.decode_transition(row, "cardId")
                self.evaluate_goal(card_id)
                self._evaluate_failed_card_feature(row, card_id)
                self._last_processed_seq = row.get("seq")
                return HANDLED
            if channel == events_log.FEATURE_TRANSITION_TOPIC:
                self.evaluate_feature(
                    contract.decode_transition(row, "featureId"))
                self._last_processed_seq = row.get("seq")
                return HANDLED
            if channel == events_log.GOAL_ITERATION_TOPIC:
                # Edge condition: the iteration context the event
                # carries is what the delivery renders (there is no
                # state predicate to re-evaluate).
                payload = contract.decode_goal_iteration(row)
                self.evaluate_iteration(
                    payload["cardId"],
                    {"iteration": payload.get("iteration"),
                     "status": payload.get("status"),
                     "steps": payload.get("steps")})
                self._last_processed_seq = row.get("seq")
                return HANDLED
        except Exception:
            logger.error("watch dispatcher: evaluation of seq %s raised",
                         row.get("seq"), exc_info=True)
            return FAILED
        return IGNORED

    def _evaluate_failed_card_feature(self, row: dict, card_id: str) -> None:
        """Eagerly evaluate the parent feature when a card failed.

        Only the ``failed`` column triggers the extra evaluation: the
        other moves are the goal watch's business, and the feature's
        own status transitions have their own events. The
        authoritative column is re-read from the store (never trusted
        from the event payload — the authoritative-state rule); the
        parent feature id comes from the freshly read card record.

        Best-effort by contract: the row's outcome is already decided
        by the goal evaluation that ran first, so any failure here is
        logged at debug and swallowed — the goal evaluation must not
        be undone, and the row must never be retried because of this.
        Duplicate evaluation is harmless: ``evaluate_feature``
        re-reads authoritative state and the fire is one conditional
        UPDATE, so a later sweep can never fire twice.
        """
        try:
            card = self._card(card_id)
            if card is None or card.get("column") != "failed":
                return
            feature_id = card.get("feature_id")
            if not feature_id:
                logger.debug(
                    "watch dispatcher: card %s failed but carries no "
                    "feature id; no parent-feature evaluation", card_id)
                return
            self.evaluate_feature(feature_id)
        except Exception:
            logger.debug(
                "watch dispatcher: failed-card parent-feature evaluation "
                "for card %s (seq %s) failed", card_id, row.get("seq"),
                exc_info=True)

    def _health_data(self) -> dict:
        """The heartbeat payload: cursor position, lag, subscription state.

        Cheap reads only (the log and the board db are local SQLite);
        a lookup failure degrades to ``None`` fields rather than
        breaking the pass. ``pending_subscriptions`` counts the rows
        still awaiting evaluation (triage aid); ``queued_notifications``
        counts the in-memory per-chat serialization queues.
        """
        data = {
            "last_processed_seq": self._last_processed_seq,
            "jobs_acked": self._last_pass_acked,
            "pending_subscriptions": None,
            "queued_notifications": sum(
                len(queue) for queue in self._pending.values()),
            "cursor": None,
            "latest_seq": None,
            "lag": None,
        }
        try:
            log = self._log()
            cursor = log.get_cursor(CONSUMER_NAME)
            latest = log.latest_seq()
            data["cursor"] = cursor
            data["latest_seq"] = latest
            data["lag"] = max(0, latest - cursor)
        except Exception:  # noqa: BLE001 - health data is informational
            logger.debug("watch dispatcher: health data lookup failed",
                         exc_info=True)
        try:
            with self.store._board() as conn:  # noqa: SLF001 - store seam
                row = conn.execute(
                    "SELECT COUNT(*) FROM watch_subscriptions "
                    "WHERE status = ?",
                    (watch_support.STATUS_PENDING,)).fetchone()
            data["pending_subscriptions"] = row[0]
        except Exception:  # noqa: BLE001 - health data is informational
            logger.debug("watch dispatcher: pending subscription count "
                         "failed", exc_info=True)
        return data

    def _log(self):
        return self.event_log or events_log.get_default_log()

