#!/usr/bin/env python3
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
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
import uuid

try:
    from ralphman import events_log
    from ralphman import turns as turn_manager_module
except ImportError:  # running with ralphman/ itself on sys.path (server)
    import sys as _sys
    _sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import events_log
    import turns as turn_manager_module

try:
    from tools import watch_support
except ImportError:  # running with ralphman/ itself on sys.path
    import sys as _sys
    _sys.path.insert(0, os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))))
    from tools import watch_support

#: The durable-queue consumer name for the dispatcher thread.
CONSUMER_NAME = "watch-dispatcher"

#: How long the consumer thread sleeps between queue polls (seconds).
POLL_INTERVAL = 0.25

#: Bounded drain grace period (seconds, goal 35): the consumer thread
#: checks the stop event at its loop top and between polls, so a
#: well-behaved thread exits within one poll interval. A thread still
#: alive after the grace period is abandoned (logged) instead of
#: blocking shutdown forever.
STOP_GRACE_TIMEOUT = 5.0

#: How many history rows the notification result carries (bounded).
HISTORY_ROWS = 5

#: The durable topics the dispatcher reacts to.
RELEVANT_TOPICS = (
    events_log.GOAL_TRANSITION_TOPIC,
    events_log.FEATURE_TRANSITION_TOPIC,
    events_log.PIPELINE_FINISHED_TOPIC,
    events_log.BOARD_CHANNEL,
)

#: The board-channel event types that carry a card/feature record.
_CARD_EVENTS = ("card_moved", "card_updated", "card_deleted")
_FEATURE_EVENTS = ("feature_moved", "feature_updated", "feature_deleted")


class WatchDispatcher:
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

    # -- evaluation (authoritative state, idempotent fire) --------------------

    def evaluate_goal(self, card_id: str) -> int:
        """Evaluate the pending goal subscriptions for one card.

        Re-reads the card's column from the DB (never trusts the event
        payload), fires every pending subscription whose condition is
        satisfied, and expires the pending ones when the card is gone.
        Returns the number of subscriptions fired.
        """
        fired = 0
        for sub in self._pending_for("goal", card_id):
            card = self._card(card_id)
            if card is None:
                # Lazy expiry (goal 28): the watched goal was deleted.
                self._expire(sub["id"])
                continue
            if not self._goal_satisfied(sub["condition"], card["column"]):
                continue
            if self._fire(sub):
                fired += 1
                self._deliver(sub, card)
        return fired

    def evaluate_feature(self, feature_id: str) -> int:
        """Evaluate the pending feature subscriptions for one feature.

        Same authoritative-state rule as :meth:`evaluate_goal`: the
        feature's status is re-read from the DB before firing.
        """
        fired = 0
        for sub in self._pending_for("feature", feature_id):
            feature = self._feature(feature_id)
            if feature is None:
                self._expire(sub["id"])
                continue
            if not self._feature_satisfied(sub["condition"],
                                           feature["status"]):
                continue
            if self._fire(sub):
                fired += 1
                self._deliver(sub, feature)
        return fired

    def _goal_satisfied(self, condition: str, column: str) -> bool:
        """The goal condition vocabulary (tools.watch_support)."""
        if condition == "done":
            return column == "done"
        if condition == "failed":
            return column == "failed"
        # 'any': the goal leaves 'wip' (reaches done or failed).
        return column in ("done", "failed")

    def _feature_satisfied(self, condition: str, status: str) -> bool:
        """The feature condition vocabulary (tools.watch_support)."""
        if condition == "complete":
            return status == "complete"
        if condition == "attention":
            return status == "attention"
        # 'left_running': any terminal-ish move out of 'running'.
        return status in ("complete", "attention", "draft", "reviewing")

    # -- the fire (idempotent) ------------------------------------------------

    def _fire(self, sub: dict) -> bool:
        """Mark one pending subscription ``fired``; True when it fired.

        One conditional UPDATE (``WHERE status = 'pending'``): a
        duplicate event for an already-fired subscription fires
        nothing (the goal's idempotency rule).
        """
        try:
            with self.store._board() as conn:  # noqa: SLF001 - store seam
                cur = conn.execute(
                    "UPDATE watch_subscriptions SET status = ?, "
                    "fired_at = ? WHERE id = ? AND status = ?",
                    (watch_support.STATUS_FIRED, time.time(), sub["id"],
                     watch_support.STATUS_PENDING))
                return cur.rowcount == 1
        except Exception:  # noqa: BLE001 - a broken fire is not fatal
            return False

    def _expire(self, sub_id: int) -> None:
        """Mark one pending subscription ``expired`` (best-effort)."""
        try:
            with self.store._board() as conn:  # noqa: SLF001 - store seam
                conn.execute(
                    "UPDATE watch_subscriptions SET status = ? "
                    "WHERE id = ? AND status = ?",
                    (watch_support.STATUS_EXPIRED, sub_id,
                     watch_support.STATUS_PENDING))
        except Exception:  # noqa: BLE001 - expiry is best-effort
            pass

    # -- delivery (per-chat serialization) -------------------------------------

    def _deliver(self, sub: dict, target: dict) -> None:
        """Deliver one fired subscription's notification to its chat.

        The notification is a message pair appended in one step (an
        assistant message carrying a copy of the watch tool call with
        a fresh call_id, then the ``tool``-role result for that
        call_id), followed by a resume turn request. When the chat has
        a turn in flight the pair is queued and delivered when the
        turn completes (``TurnBusyError`` becomes a queue).
        """
        try:
            self.chat_store.get_chat(sub["chat_id"])
        except Exception:  # noqa: BLE001 - the chat is gone
            self._log_drop(sub, "chat deleted before delivery")
            return
        # Per-chat serialization: when a turn is in flight the
        # notification waits in the per-chat pending queue and is
        # delivered when the turn completes (``TurnBusyError`` becomes
        # a queue instead of a rejection). The message pair is appended
        # at delivery time, so the pair and its resume turn stay in
        # order even when several notifications queue up.
        if self.turn_manager.is_running(sub["chat_id"]):
            self._enqueue(sub["chat_id"], sub, target)
            return
        self._start_delivery(sub, target)

    def _can_start(self, chat_id: str) -> bool:
        """True when a turn may be started for ``chat_id`` right now.

        A chat whose notifications are being drained is off-limits:
        the drain runs on the completing worker thread, and starting a
        turn from that thread would deadlock (the worker would wait
        for its own join).
        """
        if self.turn_manager.is_running(chat_id):
            return False
        # The drain runs on the completing worker thread: even though
        # the turn has ended, ``is_running`` may still report it (the
        # manager keeps the finished turn until the next start). The
        # worker thread object is the authoritative liveness signal:
        # while it is alive, starting a new turn for the chat would
        # race the worker's own completion handling.
        if self._worker_alive(chat_id):
            return False
        return True

    def _worker_alive(self, chat_id: str) -> bool:
        """True while the chat's last worker thread is still exiting.

        ``TurnManager`` keeps the finished turn in ``_turns`` until the
        next start, so ``is_running`` can report a turn that has
        already ended. The worker thread object is the authoritative
        liveness signal: while it is alive, starting a new turn for the
        chat would deadlock (the new worker's ``thread.start()`` joins
        the dying worker).
        """
        turn = self.turn_manager.get_turn(chat_id)
        thread = getattr(turn, "thread", None) if turn is not None else None
        return thread is not None and thread.is_alive()

    def _start_delivery(self, sub: dict, target: dict) -> None:
        """Append the notification pair and start the resume turn.

        The pair is appended first: the resume turn runs from the
        persisted history, so the pair must be stored before the engine
        reads it. A :class:`TurnBusyError` from the start (a turn
        slipped in between the check and the start) degrades to a
        queue: the pair is removed again so it is re-appended at the
        queued delivery (the pair must never be stored twice).
        """
        self._append_notification(sub, target)
        if not self._can_start(sub["chat_id"]):
            # A turn slipped in between the check and the start (or a
            # drain is in progress): degrade to a queue. The pair is
            # removed again so it is re-appended at the queued
            # delivery (the pair must never be stored twice).
            self._remove_notification(sub)
            self._enqueue(sub["chat_id"], sub, target)
            return
        # The completion hook is registered *before* the start: the
        # hook delivers any notifications queued during the turn (in
        # order) when the turn ends, and registering after the start
        # would race the worker's completion.
        self._register_completion(sub["chat_id"])
        try:
            self.turn_manager.start_turn(
                sub["chat_id"], self._resume_worker(sub["chat_id"]))
        except turn_manager_module.TurnBusyError:
            self._remove_notification(sub)
            self._enqueue(sub["chat_id"], sub, target)
            return

    def _remove_notification(self, sub: dict) -> None:
        """Remove the notification pair appended by a failed delivery.

        The pair is the chat's last two messages (the assistant message
        carrying the fresh call_id and its ``tool`` result); removing
        them keeps the stored history consistent when the delivery
        degrades to a queue (the pair is re-appended at delivery).
        """
        try:
            messages = self.chat_store.list_messages(sub["chat_id"])
        except Exception:  # noqa: BLE001 - best-effort cleanup
            return
        if len(messages) < 2:
            return
        last, second_last = messages[-1], messages[-2]
        call_id = None
        if (last.get("role") == "tool"
                and second_last.get("role") == "assistant"
                and second_last.get("tool_calls")):
            call_id = last.get("tool_call_id")
            if call_id != second_last["tool_calls"][0].get("id"):
                return
        try:
            with self.chat_store._catalogue() as conn:  # noqa: SLF001
                conn.execute(
                    "DELETE FROM messages WHERE chat_id = ? AND seq IN (?, ?)",
                    (sub["chat_id"], second_last["seq"], last["seq"]))
        except Exception:  # noqa: BLE001 - best-effort cleanup
            pass

    def _resume_worker(self, chat_id: str):
        """The ``run(turn)`` body of a notification resume turn.

        The turn itself is the Goal 30 entry point
        (:func:`chat_api.resume_chat_turn`): the engine runs from the
        persisted history (the notification pair is already stored),
        no user text is involved.
        """
        def run(turn):
            try:
                self._resume(chat_id)
                turn.state = "completed"
            except Exception as exc:  # noqa: BLE001 - reported via state
                turn.error = str(exc) or exc.__class__.__name__
                turn.state = "error"
        return run

    def _resume(self, chat_id: str) -> None:
        """Run the Goal 30 resume entry point (injectable seam)."""
        if self._resume_fn is not None:
            self._resume_fn(chat_id)
            return
        try:
            import chat_api
            chat_api.resume_chat_turn(chat_id)
        except ImportError:
            pass  # no chat engine in this process; the pair is stored

    def _register_completion(self, chat_id: str) -> None:
        """Register the turn-completion hook for one chat (once per chat).

        When the chat's turn ends, any notifications queued for the
        chat during the turn are delivered in order. The hook is
        registered before the turn starts (the turn object does not
        exist yet at registration time), so it can never miss the
        worker's completion.
        """
        with self._lock:
            if chat_id in self._hooked:
                return
            self._hooked.add(chat_id)

        def on_complete(completed_chat_id, _turn):
            with self._lock:
                self._hooked.discard(completed_chat_id)
            # The drain runs on this worker's thread: until the worker
            # exits, no turn may be started for the chat (the new
            # worker's start would join the dying worker). The flag is
            # set *before* the drain so a drain that cannot start a
            # turn hands the queue to a wait-drain thread instead of
            # giving up.
            with self._lock:
                self._drain_wait.add(completed_chat_id)
            try:
                self._drain(completed_chat_id)
            finally:
                pass

        try:
            self.turn_manager.on_complete(chat_id, on_complete)
        except Exception:  # noqa: BLE001 - the hook is best-effort
            with self._lock:
                self._hooked.discard(chat_id)

    def _enqueue(self, chat_id: str, sub: dict, target: dict) -> None:
        """Queue one notification for delivery after the chat's turn.

        The completion hook is registered here too — not only at
        delivery start: the in-flight turn that caused the queueing
        may have started before any dispatcher delivery (e.g. a user
        message turn), so without a hook registered *now* the queue
        would never drain when that turn ends.
        """
        with self._lock:
            self._pending.setdefault(chat_id, []).append((sub, target))
        self._register_completion(chat_id)

    def _drain(self, chat_id: str) -> None:
        """Deliver every queued notification for one chat, in order.

        Runs on the completing worker thread (the ``on_complete``
        hook): while the drain is in progress the chat is marked as
        draining so no resume turn is started from this thread (that
        would deadlock the worker on its own join). Queued
        notifications that cannot be delivered now are re-queued and
        left for the next completion hook.

        When the drain cannot start a turn (the completing worker has
        not exited yet), the queue is handed to a short-lived drain
        thread that waits for the worker to exit and then delivers —
        the drain must not simply give up, or the queue would only
        drain on the *next* completion hook (which may never come).
        """
        with self._lock:
            self._draining[chat_id] = threading.get_ident()
        try:
            while True:
                with self._lock:
                    queue = self._pending.get(chat_id) or []
                    if not queue:
                        self._pending.pop(chat_id, None)
                        return
                    sub, target = queue.pop(0)
                try:
                    self.chat_store.get_chat(sub["chat_id"])
                except Exception:  # noqa: BLE001 - the chat is gone
                    self._log_drop(sub, "chat deleted before delivery")
                    continue
                if not self._can_start(chat_id):
                    # A new turn started between the drain and the
                    # start (or the completing worker has not exited
                    # yet): re-queue at the front and stop draining.
                    with self._lock:
                        self._pending.setdefault(chat_id, []).insert(
                            0, (sub, target))
                        waiting = chat_id in self._drain_wait
                    if waiting:
                        # The completing worker is still exiting on
                        # this thread: hand the queue to a drain thread
                        # that waits for the worker to exit, then
                        # delivers (the queue must not wait for a
                        # completion hook that may never come).
                        self._spawn_wait_drain(chat_id)
                    return
                self._start_delivery(sub, target)
                # After a delivery the worker may still be exiting
                # (the drain runs on its thread): keep looping only
                # while a turn can actually be started.
                if not self._can_start(chat_id):
                    continue
        finally:
            with self._lock:
                self._draining.pop(chat_id, None)

    def _spawn_wait_drain(self, chat_id: str) -> None:
        """Start a thread that drains ``chat_id`` once its worker exits.

        Used when the drain ran on the completing worker's own thread:
        the worker has not exited yet, so starting a turn now would
        deadlock (the new worker's ``thread.start()`` joins the dying
        worker). The drain thread waits for the worker to exit and then
        drains the queue.
        """
        def wait_and_drain():
            # Wait for the completing worker thread to exit — the
            # authoritative liveness signal. The ``_drain_wait`` flag
            # is only a marker that a wait-drain is pending; it is
            # cleared here once the worker is gone (the worker itself
            # never clears it: it is still inside the completion hook
            # while the drain runs).
            deadline = time.time() + 5.0
            while time.time() < deadline:
                if not self._worker_alive(chat_id):
                    break
                time.sleep(0.01)
            with self._lock:
                self._drain_wait.discard(chat_id)
            # The worker has exited (or the wait timed out): the queue
            # can be delivered now.
            self._drain(chat_id)

        threading.Thread(target=wait_and_drain,
                         name="ralphman-watch-drain-%s" % chat_id,
                         daemon=True).start()

    # -- the notification message pair ------------------------------------------

    def _append_notification(self, sub: dict, target: dict) -> None:
        """Append the notification message pair to the chat, in one step.

        The assistant message carries a copy of the watch tool call
        with a **fresh call_id** (a message-level artifact only — the
        subscription table still holds exactly one subscription; no
        re-registration), followed by the ``tool``-role result for
        that fresh call_id.
        """
        call_id = "watch_" + uuid.uuid4().hex[:16]
        arguments = self._tool_arguments(sub)
        tool_calls = [{
            "id": call_id,
            "type": "function",
            "function": {
                "name": self._tool_name(sub),
                "arguments": json.dumps(arguments),
            },
        }]
        result = self._format_result(sub, target)
        self.chat_store.add_message(sub["chat_id"], "assistant", "",
                                    tool_calls=tool_calls)
        self.chat_store.add_message(sub["chat_id"], "tool", result,
                                    tool_call_id=call_id)

    def _tool_name(self, sub: dict) -> str:
        return "goal_watch" if sub["target_kind"] == "goal" else "feature_watch"

    def _tool_arguments(self, sub: dict) -> dict:
        """The watch tool call arguments (the copy's ``function.arguments``)."""
        if sub["target_kind"] == "goal":
            return {"goal_id": sub["target_id"],
                    "until": sub["condition"]}
        return {"feature_id": sub["target_id"],
                "until": sub["condition"]}

    def _format_result(self, sub: dict, target: dict) -> str:
        """The bounded notification result (final record + history rows).

        Mirrors the old ``goal_watch`` output shape: the final record
        (the goal card / the feature) plus the last few history rows.
        """
        lines = []
        if sub["target_kind"] == "goal":
            lines.append("Watch fired: goal %s reached '%s'."
                         % (sub["target_id"], target["column"]))
            lines.append("Goal: %s" % target["title"])
            lines.append("Column: %s" % target["column"])
            if target.get("exit_status"):
                lines.append("Exit status: %s" % target["exit_status"])
            if target.get("error"):
                lines.append("Error: %s" % target["error"])
            history = self._safe_history("card", sub["target_id"])
        else:
            lines.append("Watch fired: feature %s status is '%s'."
                         % (sub["target_id"], target["status"]))
            lines.append("Feature: %s" % target["title"])
            lines.append("Status: %s" % target["status"])
            if target.get("needs_attention"):
                lines.append("Needs attention: yes")
            history = self._safe_history("feature", sub["target_id"])
        if history:
            lines.append("")
            lines.append("Recent history:")
            for row in history:
                lines.append("- %s -> %s (%s)"
                             % (row.get("from_column") or "-",
                                row.get("to_column") or "-",
                                row.get("reason") or "-"))
        return "\n".join(lines)

    def _safe_history(self, kind: str, target_id: str) -> list:
        """The last :data:`HISTORY_ROWS` history rows (best-effort)."""
        try:
            if kind == "card":
                rows = self.store.card_history(target_id)
            else:
                rows = self.store.feature_history(target_id)
        except Exception:  # noqa: BLE001 - history is decoration
            return []
        return rows[-HISTORY_ROWS:]

    def _deliver_fired(self) -> int:
        """Deliver every ``fired`` subscription whose pair is missing.

        The goal 33 replay path: a subscription marked ``fired`` by a
        process that died before the notification pair reached the chat
        store is delivered exactly once by the restarted process. The
        delivery marker is the message pair itself (the last two
        messages of the chat carrying the watch tool call): a chat
        whose last pair is a watch notification is considered
        delivered; otherwise the pair is (re-)appended and the resume
        turn requested. Returns the number of deliveries performed.
        """
        delivered = 0
        for sub in self._fired_subscriptions():
            if self._delivered(sub):
                continue
            try:
                self.chat_store.get_chat(sub["chat_id"])
            except Exception:  # noqa: BLE001 - the chat is gone
                self._log_drop(sub, "chat deleted before delivery")
                continue
            target = (self._card(sub["target_id"]) if sub["target_kind"] == "goal"
                      else self._feature(sub["target_id"]))
            if target is None:
                continue  # the target vanished: nothing to deliver
            self._start_delivery(sub, target)
            delivered += 1
        return delivered

    def _fired_subscriptions(self) -> list:
        """Every ``fired`` subscription row, oldest first."""
        try:
            with self.store._board() as conn:  # noqa: SLF001 - store seam
                rows = conn.execute(
                    "SELECT id, chat_id, target_kind, target_id, condition, "
                    "status, created, fired_at FROM watch_subscriptions "
                    "WHERE status = ? ORDER BY id",
                    (watch_support.STATUS_FIRED,)).fetchall()
            return [dict(row) for row in rows]
        except Exception:  # noqa: BLE001 - an empty replay is not fatal
            return []

    def _delivered(self, sub: dict) -> bool:
        """True when the subscription's notification pair is in the chat.

        The pair is the delivery marker: the chat's last two messages
        are the assistant message carrying a watch tool call and its
        ``tool`` result. A chat whose tail is not a watch pair has not
        received this notification (the pair was lost with the process
        that fired the subscription).
        """
        try:
            messages = self.chat_store.list_messages(sub["chat_id"])
        except Exception:  # noqa: BLE001 - an unreadable chat replays
            return False
        if len(messages) < 2:
            return False
        last, second_last = messages[-1], messages[-2]
        if (last.get("role") == "tool"
                and second_last.get("role") == "assistant"
                and second_last.get("tool_calls")):
            call_id = last.get("tool_call_id")
            if call_id and call_id == second_last["tool_calls"][0].get("id"):
                return True
        return False

    # -- the sweep backstop ------------------------------------------------------

    def sweep(self) -> int:
        """Re-evaluate every pending subscription (housekeeping backstop).

        The coordinator's housekeeping thread calls this periodically,
        so transitions that bypassed the hooks (manual DB moves,
        direct store writes) still fire. The sweep is a backstop, not
        the primary mechanism — the hook path is. Returns the number
        of subscriptions fired.
        """
        fired = 0
        for sub in self._pending_subscriptions():
            if sub["target_kind"] == "goal":
                fired += self.evaluate_goal(sub["target_id"])
            else:
                fired += self.evaluate_feature(sub["target_id"])
        # Goal 33 delivery replay: a subscription fired by a process
        # that died before the notification pair was stored is
        # delivered exactly once here (the pair is the marker).
        fired += self._deliver_fired()
        return fired

    # -- subscription queries ----------------------------------------------------

    def _pending_subscriptions(self) -> list:
        """Every pending subscription row, oldest first."""
        try:
            with self.store._board() as conn:  # noqa: SLF001 - store seam
                rows = conn.execute(
                    "SELECT id, chat_id, target_kind, target_id, condition, "
                    "status, created, fired_at FROM watch_subscriptions "
                    "WHERE status = ? ORDER BY id",
                    (watch_support.STATUS_PENDING,)).fetchall()
            return [dict(row) for row in rows]
        except Exception:  # noqa: BLE001 - an empty sweep is not fatal
            return []

    def _pending_for(self, target_kind: str, target_id: str) -> list:
        """The pending subscriptions for one target, oldest first."""
        try:
            with self.store._board() as conn:  # noqa: SLF001 - store seam
                rows = conn.execute(
                    "SELECT id, chat_id, target_kind, target_id, condition, "
                    "status, created, fired_at FROM watch_subscriptions "
                    "WHERE target_kind = ? AND target_id = ? "
                    "AND status = ? ORDER BY id",
                    (target_kind, target_id,
                     watch_support.STATUS_PENDING)).fetchall()
            return [dict(row) for row in rows]
        except Exception:  # noqa: BLE001 - an empty result is not fatal
            return []

    # -- authoritative-state reads ------------------------------------------------

    def _card(self, card_id: str):
        try:
            return self.store.get_card(card_id)
        except Exception:  # noqa: BLE001 - a vanished card counts as gone
            return None

    def _feature(self, feature_id: str):
        try:
            return self.store.get_feature(feature_id)
        except Exception:  # noqa: BLE001 - a vanished feature counts as gone
            return None

    def _log(self):
        return self.event_log or events_log.get_default_log()

    def _log_drop(self, sub: dict, reason: str) -> None:
        """Log a dropped notification (chat deleted) silently."""
        print("watch dispatcher: subscription #%s dropped (%s)"
              % (sub["id"], reason), file=sys.stderr, flush=True)