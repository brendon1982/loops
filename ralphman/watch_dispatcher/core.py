"""The watch dispatcher: evaluate, fire, serialize per chat (goal 29).

The consumer side of the watch machinery. When a board event lands,
pending ``watch_subscriptions`` rows (goal 28) whose condition is now
satisfied must fire: the notification is delivered to the target chat
as a tool-result message pair, serialized against any turn already in
flight.

Design (settled per the goal)
-----------------------------

* **Dedicated consumer thread** fed by the durable queue
  (:mod:`events_log`, goal 27): the thread reads the durable topics
  (``goal.transition``, ``feature.transition``, ``pipeline.finished``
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
  then deliver a notification to the target chat as a message pair
  appended in one step: an assistant message carrying a copy of the
  watch tool call with a **fresh call_id** (a message-level artifact
  only — the subscription table still holds exactly one subscription;
  no re-registration), followed by the ``tool``-role result for that
  fresh call_id (bounded content: the final record plus a few history
  rows). Delivery then requests a resume turn through the Goal 30
  entry point (:func:`chat_api.resume_chat_turn`).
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
* **Delivery replay (goal 33)**: a subscription marked ``fired`` by a
  process that died before the notification pair reached the chat
  store is delivered exactly once by the restarted process
  (:meth:`WatchDispatcher._deliver_fired`, run at startup and by the
  housekeeping sweep). The message pair itself is the delivery
  marker: a chat whose tail is a watch notification is considered
  delivered; otherwise the pair is (re-)appended and the resume turn
  requested. The fire stays idempotent (goal 29) — the replay only
  ever re-delivers, never re-fires.

The former single-module ``ralphman/watch_dispatcher.py`` was split into
focused submodules (no file exceeds ~500 lines):

* :mod:`ralphman.watch_dispatcher._common` — the shared constants and
  the dual-import bootstrap;
* :mod:`ralphman.watch_dispatcher.evaluation` — the
  :class:`~ralphman.watch_dispatcher.evaluation.EvaluationMixin`
  (authoritative-state condition checks, the idempotent fire, the
  sweep backstop);
* :mod:`ralphman.watch_dispatcher.delivery` — the
  :class:`~ralphman.watch_dispatcher.delivery.DeliveryMixin`
  (per-chat notification serialization and the goal 33 replay);
* :mod:`ralphman.watch_dispatcher.core` — the :class:`WatchDispatcher`
  class itself (lifecycle, the durable-queue hook path).

This ``__init__`` re-exports the public API so every existing
``from ralphman import watch_dispatcher`` / ``import watch_dispatcher``
consumer keeps working unchanged.
"""

from __future__ import annotations

import sys
import threading

from ._common import (
    CONSUMER_NAME,
    POLL_INTERVAL,
    STOP_GRACE_TIMEOUT,
    events_log,
    turn_manager_module,
)
from .delivery import DeliveryMixin
from .evaluation import EvaluationMixin


class WatchDispatcher(EvaluationMixin, DeliveryMixin):
    """Evaluates pending watch subscriptions and fires them per chat.

    ``board_store`` is the :class:`board.BoardStore` (the authoritative
    state reads and the subscription queries); ``chat_store`` the
    :class:`chats.ChatStore` (the notification message pair);
    ``event_log`` the durable :class:`events_log.EventLog` (the queue
    the consumer thread reads). ``turn_manager`` and ``resume_fn`` are
    injectable seams for tests: ``resume_fn(chat_id)`` is the Goal 30
    entry point that runs the resume turn (default
    ``chat_api.resume_chat_turn``).
    """

    def __init__(self, board_store, chat_store, event_log=None,
                 turn_manager=None, resume_fn=None,
                 poll_interval: float = POLL_INTERVAL):
        self.store = board_store
        self.chat_store = chat_store
        self.event_log = event_log
        # Resolved lazily (property): ``turns.manager`` is a module-level
        # singleton that tests may replace, and the module may be
        # imported twice under different names (``turns`` vs
        # ``ralphman.turns``) — binding the object at construction time
        # would pin the wrong manager.
        self._turn_manager = turn_manager
        self._resume_fn = resume_fn
        self._poll_interval = poll_interval
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        # Per-chat pending notification queues (goal 29 serialization):
        # a notification whose chat has a turn in flight waits here and
        # is delivered when the turn completes.
        self._pending: dict[str, list] = {}
        # Chats whose queued notifications are being drained right now
        # (the drain runs on the completing worker thread, so a drain
        # must never start a turn for the chat it is draining). The
        # worker thread itself is also recorded: ``TurnManager`` keeps
        # the finished turn in ``_turns`` until the next start, so
        # ``is_running`` can still report the just-completed turn as
        # running while the drain executes on that very thread.
        self._draining: dict = {}
        # Chats whose drain is waiting for the completing worker to
        # exit: the drain runs on that worker's thread, so it must not
        # start a turn for the chat until the worker is gone (the new
        # worker's ``thread.start()`` would join the dying worker and
        # deadlock). The flag is set by the completion hook before the
        # drain and cleared by the wait-drain thread once the worker
        # has exited (see ``_spawn_wait_drain``).
        self._drain_wait: set = set()
        # Chats with a completion hook registered (the hook delivers
        # queued notifications when the chat's turn ends). Keyed by
        # chat id, not turn id: the hook must be registered *before*
        # the turn starts, so the turn object does not exist yet at
        # registration time.
        self._hooked: set = set()

    # -- lifecycle ----------------------------------------------------------

    @property
    def turn_manager(self):
        """The turn manager, resolved lazily (see ``__init__``)."""
        if self._turn_manager is None:
            self._turn_manager = turn_manager_module.manager
        return self._turn_manager

    @property
    def is_running(self) -> bool:
        thread = self._thread
        return thread is not None and thread.is_alive()

    def start(self) -> None:
        """Start the consumer thread. No-op when already running.

        The goal 33 delivery replay runs first: a subscription fired
        by the previous process but never delivered (the pair never
        reached the chat store) is delivered exactly once before the
        consumer thread starts polling.
        """
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            try:
                self._deliver_fired()
            except Exception:  # noqa: BLE001 - the replay is best-effort
                pass
            self._thread = threading.Thread(
                target=self._run, name="ralphman-watch-dispatcher",
                daemon=True)
            self._thread.start()

    def stop(self, timeout: float = STOP_GRACE_TIMEOUT) -> None:
        """Stop the consumer thread. Safe to call when not running.

        The join is bounded (goal 35): a thread still alive after the
        grace period is abandoned (logged) — shutdown must never block
        on a consumer that ignores its stop event.
        """
        self._stop_event.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout)
            if thread.is_alive():
                print("watch dispatcher: thread still running after the "
                      "bounded drain (%.1fs); abandoning it (daemon thread, "
                      "it exits on its own)." % (timeout,),
                      file=sys.stderr, flush=True)
        with self._lock:
            self._thread = None

    def _run(self) -> None:
        """The consumer thread body: poll the durable queue, evaluate."""
        while not self._stop_event.is_set():
            try:
                self.consume_once()
            except Exception:  # noqa: BLE001 - the thread must stay alive
                pass
            if self._stop_event.wait(self._poll_interval):
                break

    # -- the hook path: consume the durable queue ----------------------------

    def consume_once(self) -> int:
        """Read the durable queue and evaluate every relevant event.

        Returns the number of events processed. The cursor advances
        only after the whole batch is evaluated (at-least-once: a
        crash mid-batch re-reads the events; firing is idempotent).
        """
        log = self._log()
        rows = log.read_events(CONSUMER_NAME)
        if not rows:
            return 0
        for row in rows:
            self._evaluate_event(row)
            log.ack(CONSUMER_NAME, row["seq"])
        return len(rows)

    def _evaluate_event(self, row: dict) -> None:
        """Evaluate one durable log row against the pending subscriptions.

        The payload is only a hint about which targets to look at —
        the authoritative state is always re-read from the DB before
        firing (the goal's authoritative-state rule).
        """
        channel = row.get("channel")
        payload = row.get("payload") or {}
        if channel == events_log.BOARD_CHANNEL:
            event_type = payload.get("type") or ""
            if event_type in _CARD_EVENTS:
                card = payload.get("card") or {}
                card_id = card.get("id") or payload.get("cardId")
                if card_id:
                    self.evaluate_goal(card_id)
            elif event_type in _FEATURE_EVENTS:
                feature = payload.get("feature") or {}
                feature_id = feature.get("id") or payload.get("featureId")
                if feature_id:
                    self.evaluate_feature(feature_id)
            return
        if channel == events_log.GOAL_TRANSITION_TOPIC:
            card_id = payload.get("cardId") or payload.get("id")
            if card_id:
                self.evaluate_goal(card_id)
            return
        if channel == events_log.FEATURE_TRANSITION_TOPIC:
            feature_id = payload.get("featureId") or payload.get("id")
            if feature_id:
                self.evaluate_feature(feature_id)
            return
        if channel == events_log.PIPELINE_FINISHED_TOPIC:
            feature_id = payload.get("featureId") or payload.get("id")
            if feature_id:
                self.evaluate_feature(feature_id)
            return

    def _log(self):
        return self.event_log or events_log.get_default_log()

