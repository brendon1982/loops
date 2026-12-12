#!/usr/bin/env python3
"""Unit tests for the watch dispatcher (ralphman/watch_dispatcher.py).

The chat engine is never invoked: the resume entry point is injected as
a fake (``resume_fn``), and the turn manager is the real one (the
serialization contract under test). The board store is a real
``BoardStore`` and the chat store a real ``ChatStore`` in temp dirs.

Run with:  python -m unittest ralphman.tests.test_watch_dispatcher -v
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "migrations"))

try:
    from ralphman import migrations
except ImportError:  # running with ralphman/ itself on sys.path
    import migrations

import board_migrations  # noqa: E402,F401  (registers the schemas)
import chat_migrations  # noqa: E402,F401  (registers the schemas)
import events_log  # noqa: E402
import turns as turn_manager_module  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from db_template import BoardTemplateMixin  # noqa: E402
from board import BoardStore  # noqa: E402
from chats import ChatStore  # noqa: E402
from watch_dispatcher import WatchDispatcher  # noqa: E402
from tools import watch_support  # noqa: E402


class WatchDispatcherTest(BoardTemplateMixin, unittest.TestCase):
    # The dispatcher's consumer thread and the turn workers touch the
    # board database concurrently: keep the production WAL default.
    template_journal_mode = None

    def setUp(self):
        super().setUp()
        # The durable event log (goal 27) points at this test's board db.
        self.log = events_log.EventLog(self.board_path)
        events_log.set_default_log(self.log)
        # A real chat store in the test's temp dir.
        self.chat_store = ChatStore(
            os.path.join(self.tmpdir, "chats.db"), journal_mode=None)
        # The resume entry point (goal 30) is injected as a fake: every
        # call is recorded; no engine, no network.
        self.resume_calls = []
        self.resume_lock = threading.Lock()

        def fake_resume(chat_id):
            with self.resume_lock:
                self.resume_calls.append(chat_id)

        self._fake_resume = fake_resume
        self.dispatcher = WatchDispatcher(
            self.store, self.chat_store, event_log=self.log,
            turn_manager=turn_manager_module.manager,
            resume_fn=fake_resume, poll_interval=0.02)

    def tearDown(self):
        self.dispatcher.stop()
        turn_manager_module.manager.cancel_all()
        turn_manager_module.manager.wait_all(timeout=5.0)
        turn_manager_module.manager._turns.clear()
        turn_manager_module.manager._completions.clear()
        self.chat_store.close()
        events_log.set_default_log(None)
        super().tearDown()

    # -- helpers -----------------------------------------------------------

    def make_chat(self) -> str:
        return self.chat_store.create_chat()["id"]

    def make_card(self, title="Card", column="todo", feature_id=None) -> dict:
        return self.store.create_card(title, column=column,
                                      feature_id=feature_id)

    def make_feature(self, title="Feature", status="running") -> dict:
        return self.store.create_feature(title, status=status)

    def subscribe(self, chat_id, kind, target_id, condition=None):
        sub_id, error = watch_support.register_subscription(
            self.store, chat_id, kind, target_id, condition)
        self.assertIsNone(error)
        return sub_id

    def subscription(self, sub_id) -> dict:
        with self.store._board() as conn:  # noqa: SLF001
            row = conn.execute(
                "SELECT * FROM watch_subscriptions WHERE id = ?",
                (sub_id,)).fetchone()
        return dict(row)

    def wait_for(self, predicate, timeout: float = 5.0) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            if predicate():
                return True
            time.sleep(0.01)
        return False

    def wait_for_turn_end(self, chat_id, timeout: float = 5.0) -> bool:
        return self.wait_for(
            lambda: not turn_manager_module.manager.is_running(chat_id),
            timeout)

    def consume(self) -> int:
        """Run one consumer pass synchronously (the hook path)."""
        return self.dispatcher.consume_once()

    def start_blocking_turn(self, chat_id, gate: threading.Event):
        """Start a turn for ``chat_id`` that blocks until ``gate`` is set."""
        def run(turn):
            gate.wait(5.0)
            turn.state = "completed"
        turn_manager_module.manager.start_turn(chat_id, run)
        self.assertTrue(self.wait_for(
            lambda: turn_manager_module.manager.is_running(chat_id)))

    # -- the fire test ---------------------------------------------------------

    def test_goal_done_fires_subscription_with_message_pair(self):
        chat_id = self.make_chat()
        card = self.make_card()
        sub_id = self.subscribe(chat_id, "goal", card["id"], "done")

        self.store.move_card(card["id"], "done", reason="scheduler")
        events_log.publish_transition(events_log.GOAL_TRANSITION_TOPIC,
                                      {"cardId": card["id"]})
        self.assertEqual(self.consume(), 1)

        # The subscription is fired (with fired_at).
        sub = self.subscription(sub_id)
        self.assertEqual(sub["status"], watch_support.STATUS_FIRED)
        self.assertIsNotNone(sub["fired_at"])

        # The chat received the message pair with matching call_ids.
        messages = self.chat_store.list_messages(chat_id)
        self.assertEqual(len(messages), 2)
        assistant, tool = messages
        self.assertEqual(assistant["role"], "assistant")
        self.assertEqual(tool["role"], "tool")
        self.assertEqual(len(assistant["tool_calls"]), 1)
        call_id = assistant["tool_calls"][0]["id"]
        self.assertTrue(call_id)
        self.assertEqual(tool["tool_call_id"], call_id)
        self.assertEqual(assistant["tool_calls"][0]["function"]["name"],
                         "goal_watch")
        # The result carries the final record (bounded content).
        self.assertIn("done", tool["content"])
        self.assertIn(card["title"], tool["content"])

        # A resume turn was requested for the chat (the Goal 30 entry
        # point); wait for the worker so the turn manager is clean.
        self.assertTrue(self.wait_for(lambda: self.resume_calls))
        self.assertEqual(self.resume_calls, [chat_id])
        self.assertTrue(self.wait_for_turn_end(chat_id))

    def test_feature_condition_fires(self):
        chat_id = self.make_chat()
        feature = self.make_feature()
        sub_id = self.subscribe(chat_id, "feature", feature["id"],
                                "complete")
        self.store.update_feature(feature["id"], status="complete")
        events_log.publish_transition(events_log.FEATURE_TRANSITION_TOPIC,
                                      {"featureId": feature["id"]})
        self.assertEqual(self.consume(), 1)
        self.assertEqual(self.subscription(sub_id)["status"],
                         watch_support.STATUS_FIRED)
        messages = self.chat_store.list_messages(chat_id)
        self.assertEqual(len(messages), 2)
        self.assertEqual(messages[0]["tool_calls"][0]["function"]["name"],
                         "feature_watch")
        self.assertTrue(self.wait_for(lambda: self.resume_calls))
        self.assertTrue(self.wait_for_turn_end(chat_id))

    # -- the idempotency test ---------------------------------------------------

    def test_restart_between_fire_and_delivery_delivers_exactly_once(self):
        # Goal 33 notification replay: a restart between "condition
        # satisfied" (the subscription fired) and "notification
        # delivered" (the message pair stored) still delivers exactly
        # once after the restart. The subscription row is durable, the
        # dispatcher's cursor is durable, and the fire is idempotent —
        # the replay path is the sweep backstop plus the re-read queue.
        chat_id = self.make_chat()
        card = self.make_card()
        sub_id = self.subscribe(chat_id, "goal", card["id"], "done")
        self.store.move_card(card["id"], "done", reason="scheduler")
        events_log.publish_transition(events_log.GOAL_TRANSITION_TOPIC,
                                      {"cardId": card["id"]})

        # The old process fires the subscription (the conditional
        # UPDATE marks it ``fired``) but dies before the notification
        # pair reaches the chat store.
        self.assertEqual(self.dispatcher._fire(
            self.subscription(sub_id)), True)
        self.assertEqual(self.subscription(sub_id)["status"],
                         watch_support.STATUS_FIRED)
        self.assertEqual(self.chat_store.list_messages(chat_id), [])

        # "Restart": a brand-new dispatcher (fresh in-memory state) on
        # the same durable stores. The subscription row survived; the
        # fired row is no longer pending, so the sweep does not
        # re-fire it — the delivery replay is what must happen.
        restarted = WatchDispatcher(
            self.store, self.chat_store, event_log=self.log,
            turn_manager=turn_manager_module.manager,
            resume_fn=self._fake_resume, poll_interval=0.02)
        try:
            # The re-fired subscription is delivered exactly once: the
            # notification pair lands in the chat, one resume turn is
            # requested, and a second sweep delivers nothing more.
            self.assertEqual(restarted._deliver_fired(), 1)
            messages = self.chat_store.list_messages(chat_id)
            self.assertEqual(len(messages), 2)
            self.assertEqual(messages[0]["role"], "assistant")
            self.assertEqual(messages[1]["role"], "tool")
            self.assertTrue(self.wait_for(lambda: self.resume_calls))
            self.assertEqual(self.resume_calls, [chat_id])
            self.assertTrue(self.wait_for_turn_end(chat_id))
            self.assertEqual(restarted._deliver_fired(), 0)
            self.assertEqual(len(self.chat_store.list_messages(chat_id)), 2)
            self.assertEqual(len(self.resume_calls), 1)
        finally:
            restarted.stop()

    def test_duplicate_event_fires_nothing(self):
        chat_id = self.make_chat()
        card = self.make_card()
        sub_id = self.subscribe(chat_id, "goal", card["id"], "done")
        self.store.move_card(card["id"], "done", reason="scheduler")
        events_log.publish_transition(events_log.GOAL_TRANSITION_TOPIC,
                                      {"cardId": card["id"]})
        self.assertEqual(self.consume(), 1)
        self.assertTrue(self.wait_for(lambda: self.resume_calls))
        self.assertTrue(self.wait_for_turn_end(chat_id))

        # A duplicate event for the already-fired subscription: the
        # authoritative-state rule re-reads the column (done), but the
        # conditional fire UPDATE matches nothing.
        events_log.publish_transition(events_log.GOAL_TRANSITION_TOPIC,
                                      {"cardId": card["id"]})
        self.assertEqual(self.consume(), 1)
        self.assertEqual(self.dispatcher.evaluate_goal(card["id"]), 0)
        self.assertEqual(self.subscription(sub_id)["status"],
                         watch_support.STATUS_FIRED)
        # No second notification pair, no second resume.
        self.assertEqual(len(self.chat_store.list_messages(chat_id)), 2)
        self.assertEqual(len(self.resume_calls), 1)

    # -- the serialization test ---------------------------------------------------

    def test_notification_mid_turn_is_queued_and_delivered_in_order(self):
        chat_id = self.make_chat()
        card_a = self.make_card("A")
        card_b = self.make_card("B")
        sub_a = self.subscribe(chat_id, "goal", card_a["id"], "done")
        sub_b = self.subscribe(chat_id, "goal", card_b["id"], "done")

        # A turn is in flight for the chat: the notification must wait.
        gate = threading.Event()
        self.start_blocking_turn(chat_id, gate)

        self.store.move_card(card_a["id"], "done", reason="scheduler")
        self.store.move_card(card_b["id"], "done", reason="scheduler")
        events_log.publish_transition(events_log.GOAL_TRANSITION_TOPIC,
                                      {"cardId": card_a["id"]})
        events_log.publish_transition(events_log.GOAL_TRANSITION_TOPIC,
                                      {"cardId": card_b["id"]})
        self.assertEqual(self.consume(), 2)

        # Both subscriptions fired, but no resume ran while the turn
        # is in flight (the notifications are queued per chat).
        self.assertEqual(self.subscription(sub_a)["status"],
                         watch_support.STATUS_FIRED)
        self.assertEqual(self.subscription(sub_b)["status"],
                         watch_support.STATUS_FIRED)
        self.assertEqual(self.resume_calls, [])

        # The turn completes: the queued notifications are delivered
        # in order (one resume turn each, serialized).
        gate.set()
        self.assertTrue(self.wait_for(lambda: len(self.resume_calls) >= 1))
        self.assertTrue(self.wait_for(lambda: len(self.resume_calls) == 2))
        self.assertEqual(self.resume_calls, [chat_id, chat_id])
        self.assertTrue(self.wait_for_turn_end(chat_id))

        # Both notification pairs are stored, in fire order.
        messages = self.chat_store.list_messages(chat_id)
        self.assertEqual(len(messages), 4)
        self.assertEqual(messages[0]["role"], "assistant")
        self.assertEqual(messages[1]["role"], "tool")
        self.assertEqual(messages[2]["role"], "assistant")
        self.assertEqual(messages[3]["role"], "tool")
        self.assertEqual(messages[0]["tool_calls"][0]["id"],
                         messages[1]["tool_call_id"])
        self.assertEqual(messages[2]["tool_calls"][0]["id"],
                         messages[3]["tool_call_id"])
        self.assertIn("A", messages[1]["content"])
        self.assertIn("B", messages[3]["content"])

    # -- the coalescing test --------------------------------------------------------

    def test_three_goals_of_one_feature_fire_once_each(self):
        chat_id = self.make_chat()
        feature = self.make_feature()
        cards = [self.make_card("G%d" % i, feature_id=feature["id"])
                 for i in range(3)]
        # One subscription per goal (the same chat watches all three).
        sub_ids = [self.subscribe(chat_id, "goal", card["id"], "done")
                   for card in cards]

        # All three goals finish together; one event per goal lands.
        for card in cards:
            self.store.move_card(card["id"], "done", reason="scheduler")
            events_log.publish_transition(events_log.GOAL_TRANSITION_TOPIC,
                                          {"cardId": card["id"]})
        self.assertEqual(self.consume(), 3)

        # Each subscription fired exactly once: one notification per
        # subscription, no storms.
        for sub_id in sub_ids:
            self.assertEqual(self.subscription(sub_id)["status"],
                             watch_support.STATUS_FIRED)
        self.assertTrue(self.wait_for(
            lambda: len(self.chat_store.list_messages(chat_id)) == 6))
        messages = self.chat_store.list_messages(chat_id)
        self.assertEqual(len(messages), 6)  # 3 pairs
        for i in range(0, 6, 2):
            self.assertEqual(messages[i]["role"], "assistant")
            self.assertEqual(messages[i + 1]["role"], "tool")
            self.assertEqual(messages[i]["tool_calls"][0]["id"],
                             messages[i + 1]["tool_call_id"])
        self.assertTrue(self.wait_for(lambda: len(self.resume_calls) == 3))
        self.assertTrue(self.wait_for_turn_end(chat_id))

    # -- the expiry test -------------------------------------------------------------

    def test_chat_deleted_before_delivery_expires_subscription(self):
        chat_id = self.make_chat()
        card = self.make_card()
        sub_id = self.subscribe(chat_id, "goal", card["id"], "done")

        # A turn is in flight so the notification queues; the chat is
        # then deleted before delivery.
        gate = threading.Event()
        self.start_blocking_turn(chat_id, gate)
        self.store.move_card(card["id"], "done", reason="scheduler")
        events_log.publish_transition(events_log.GOAL_TRANSITION_TOPIC,
                                      {"cardId": card["id"]})
        self.assertEqual(self.consume(), 1)
        self.assertEqual(self.subscription(sub_id)["status"],
                         watch_support.STATUS_FIRED)

        self.chat_store.delete_chat(chat_id)
        gate.set()
        # The queued notification is dropped silently: no crash, no
        # resume turn, the worker drains cleanly.
        self.assertTrue(self.wait_for_turn_end(chat_id))
        time.sleep(0.1)
        self.assertEqual(self.resume_calls, [])

    def test_deleted_target_expires_pending_subscription(self):
        chat_id = self.make_chat()
        card = self.make_card()
        sub_id = self.subscribe(chat_id, "goal", card["id"], "done")
        self.store.delete_card(card["id"])
        events_log.publish_transition(events_log.GOAL_TRANSITION_TOPIC,
                                      {"cardId": card["id"]})
        self.assertEqual(self.consume(), 1)
        self.assertEqual(self.subscription(sub_id)["status"],
                         watch_support.STATUS_EXPIRED)
        self.assertEqual(self.chat_store.list_messages(chat_id), [])

    # -- the sweep test -----------------------------------------------------------------

    def test_manual_column_move_fires_via_sweep(self):
        chat_id = self.make_chat()
        card = self.make_card()
        sub_id = self.subscribe(chat_id, "goal", card["id"], "done")

        # A manual DB move: no hook event is published at all.
        with self.store._board() as conn:  # noqa: SLF001
            conn.execute("UPDATE cards SET column = 'done' WHERE id = ?",
                         (card["id"],))

        # The hook path finds nothing...
        self.assertEqual(self.consume(), 0)
        self.assertEqual(self.subscription(sub_id)["status"],
                         watch_support.STATUS_PENDING)
        # ...but the sweep backstop fires the subscription.
        self.assertEqual(self.dispatcher.sweep(), 1)
        self.assertEqual(self.subscription(sub_id)["status"],
                         watch_support.STATUS_FIRED)
        self.assertTrue(self.wait_for(lambda: self.resume_calls))
        self.assertTrue(self.wait_for_turn_end(chat_id))

    def test_sweep_expires_deleted_target(self):
        chat_id = self.make_chat()
        card = self.make_card()
        sub_id = self.subscribe(chat_id, "goal", card["id"], "done")
        self.store.delete_card(card["id"])
        self.assertEqual(self.dispatcher.sweep(), 0)
        self.assertEqual(self.subscription(sub_id)["status"],
                         watch_support.STATUS_EXPIRED)

    # -- the board-channel hook path (goal 82) -----------------------------------------

    def test_board_channel_card_moved_fires_subscription(self):
        # Goal 82 regression: the board-channel producers stamp the
        # event type into the payload (the durable row stores only
        # (channel, payload)), so the dispatcher's board-channel
        # branch matches. Published through the real producer path
        # (board_api._common._publish_board -> the default log).
        from board_api._common import _publish_board

        chat_id = self.make_chat()
        card = self.make_card()
        sub_id = self.subscribe(chat_id, "goal", card["id"], "done")

        # The dispatcher re-reads authoritative state: the DB must
        # reflect the move before the event is published.
        self.store.move_card(card["id"], "done", reason="scheduler")
        _publish_board("card_moved", {"card": self.store.get_card(
            card["id"])})

        self.assertEqual(self.consume(), 1)
        self.assertEqual(self.subscription(sub_id)["status"],
                         watch_support.STATUS_FIRED)
        self.assertTrue(self.wait_for(lambda: self.resume_calls))
        self.assertEqual(self.resume_calls, [chat_id])
        self.assertTrue(self.wait_for_turn_end(chat_id))

    # -- the scheduler hook path (goal 83) -----------------------------------------

    def test_scheduler_done_move_fires_subscription_via_hook_path(self):
        # End to end: a real scheduler drives a card to done; its
        # lifecycle publish (board card_moved + goal.transition) fires
        # the pending subscription through the hook path — no sweep.
        from scheduler import Scheduler
        from scheduler_helpers import FakeResult, FakeRunner

        chat_id = self.make_chat()
        card = self.make_card()
        sub_id = self.subscribe(chat_id, "goal", card["id"], "done")

        scheduler = Scheduler(self.store, FakeRunner([FakeResult("complete")]),
                              poll_interval=0.01)
        scheduler.start()
        try:
            self.assertTrue(self.wait_for(
                lambda: self.store.get_card(card["id"])["column"] == "done"))
        finally:
            scheduler.stop()

        self.assertGreaterEqual(self.consume(), 1)
        self.assertEqual(self.subscription(sub_id)["status"],
                         watch_support.STATUS_FIRED)
        self.assertTrue(self.wait_for(lambda: self.resume_calls))
        self.assertEqual(self.resume_calls, [chat_id])
        self.assertTrue(self.wait_for_turn_end(chat_id))

    # -- the consumer thread (hook path end to end) ------------------------------------

    def test_consumer_thread_fires_without_manual_consume(self):
        chat_id = self.make_chat()
        card = self.make_card()
        sub_id = self.subscribe(chat_id, "goal", card["id"], "done")
        self.dispatcher.start()
        self.assertTrue(self.wait_for(lambda: self.dispatcher.is_running))

        self.store.move_card(card["id"], "done", reason="scheduler")
        events_log.publish_transition(events_log.GOAL_TRANSITION_TOPIC,
                                      {"cardId": card["id"]})
        self.assertTrue(self.wait_for(
            lambda: self.subscription(sub_id)["status"]
            == watch_support.STATUS_FIRED))
        self.assertTrue(self.wait_for(lambda: self.resume_calls))
        self.assertTrue(self.wait_for_turn_end(chat_id))


if __name__ == "__main__":
    unittest.main()