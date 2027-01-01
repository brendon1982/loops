#!/usr/bin/env python3
"""Unit tests for the watch dispatcher (ralphman/watch_dispatcher.py).

The chat engine is never invoked: the resume entry point is injected as
a fake (``resume_fn``), and the turn manager is the real one (the
serialization contract under test). The board store is a real
``BoardStore`` and the chat store a real ``ChatStore`` in temp dirs.

Run with:  python -m unittest ralphman.tests.watch.test_watch_dispatcher -v
"""

from __future__ import annotations

import os
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "..", "migrations"))

# Per-module guards (network + chat-store flush), installed below.
from ralphman.shared import chat_store_guard, network_guard  # noqa: E402


def setUpModule():
    """Install both per-module guards (network + chat-store flush)."""
    network_guard.setUpModule()
    chat_store_guard.setUpModule()


def tearDownModule():
    """Uninstall both per-module guards; the store guard reports leaks."""
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()


import ralphman.events_log  # noqa: E402
events_log = ralphman.events_log  # noqa: F811
from ralphman.chat_support import turns as turn_manager_module  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from watch_dispatcher_helpers import WatchDispatcherFixtureMixin  # noqa: E402
from ralphman.watch_dispatcher import WatchDispatcher  # noqa: E402
from tools.feature_board import watch_support  # noqa: E402


class ConditionVocabularyTest(unittest.TestCase):
    """The iteration edge condition is registered for both kinds."""

    def test_iteration_completed_is_in_both_vocabularies(self):
        self.assertIn("iteration_completed", watch_support.GOAL_CONDITIONS)
        self.assertIn("iteration_completed",
                      watch_support.FEATURE_CONDITIONS)

    def test_iteration_completed_validates_for_both_kinds(self):
        self.assertEqual(
            watch_support.validate_condition("goal", "iteration_completed"),
            "iteration_completed")
        self.assertEqual(
            watch_support.validate_condition(
                "feature", "iteration_completed"),
            "iteration_completed")


class WatchDispatcherTest(WatchDispatcherFixtureMixin, unittest.TestCase):

    # -- the fire test ---------------------------------------------------------

    def test_goal_done_fires_subscription_with_original_call_result(self):
        chat_id = self.make_chat()
        card = self.make_card()
        self.flush_seed_events()
        sub_id = self.subscribe(chat_id, "goal", card["id"], "done")
        # The parked turn: the engine stored the watch call, no result.
        call_id = self.park_watch_call(chat_id, sub_id, "goal",
                                       card["id"], "done")

        self.store.move_card(card["id"], "done", reason="scheduler")
        events_log.publish_transition(events_log.GOAL_TRANSITION_TOPIC,
                                      {"cardId": card["id"]})
        self.assertEqual(self.consume(), 1)

        # The subscription is fired (with fired_at).
        sub = self.subscription(sub_id)
        self.assertEqual(sub["status"], watch_support.STATUS_FIRED)
        self.assertIsNotNone(sub["fired_at"])

        # The chat received the real tool result against the ORIGINAL
        # call_id — no synthetic assistant copy, no fresh call_id.
        messages = self.chat_store.list_messages(chat_id)
        self.assertEqual(len(messages), 2)
        assistant, tool = messages
        self.assertEqual(assistant["role"], "assistant")
        self.assertEqual(tool["role"], "tool")
        self.assertEqual(len(assistant["tool_calls"]), 1)
        self.assertEqual(assistant["tool_calls"][0]["id"], call_id)
        self.assertEqual(tool["tool_call_id"], call_id)
        self.assertEqual(assistant["tool_calls"][0]["function"]["name"],
                         "goal_watch")
        # The result carries the final record (bounded content).
        self.assertIn("done", tool["content"])
        self.assertIn(card["title"], tool["content"])

        # A resume turn was requested for the chat (the resume entry
        # point); wait for the worker so the turn manager is clean.
        self.assertTrue(self.wait_for(lambda: self.resume_calls))
        self.assertEqual(self.resume_calls, [chat_id])
        self.assertTrue(self.wait_for_turn_end(chat_id))

    def test_feature_condition_fires(self):
        chat_id = self.make_chat()
        feature = self.make_feature()
        self.flush_seed_events()
        sub_id = self.subscribe(chat_id, "feature", feature["id"],
                                "complete")
        call_id = self.park_watch_call(chat_id, sub_id, "feature",
                                       feature["id"], "complete")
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
        # The result answers the original parked call.
        self.assertEqual(messages[1]["tool_call_id"], call_id)
        self.assertTrue(self.wait_for(lambda: self.resume_calls))
        self.assertTrue(self.wait_for_turn_end(chat_id))

    # -- the idempotency test ---------------------------------------------------

    def test_restart_between_fire_and_delivery_delivers_exactly_once(self):
        # Notification replay: a restart between "condition
        # satisfied" (the subscription fired) and "notification
        # delivered" (the message pair stored) still delivers exactly
        # once after the restart. The subscription row is durable, the
        # dispatcher's cursor is durable, and the fire is idempotent —
        # the replay path is the sweep backstop plus the re-read queue.
        chat_id = self.make_chat()
        card = self.make_card()
        self.flush_seed_events()
        sub_id = self.subscribe(chat_id, "goal", card["id"], "done")
        call_id = self.park_watch_call(chat_id, sub_id, "goal",
                                       card["id"], "done")
        self.store.move_card(card["id"], "done", reason="scheduler")
        events_log.publish_transition(events_log.GOAL_TRANSITION_TOPIC,
                                      {"cardId": card["id"]})

        # The old process fires the subscription (the conditional
        # UPDATE marks it ``fired``) but dies before the tool result
        # reaches the chat store.
        self.assertEqual(self.dispatcher._fire(
            self.subscription(sub_id)), True)
        self.assertEqual(self.subscription(sub_id)["status"],
                         watch_support.STATUS_FIRED)
        # Only the parked call is stored: the result was lost.
        messages = self.chat_store.list_messages(chat_id)
        self.assertEqual(len(messages), 1)
        self.assertEqual(messages[0]["role"], "assistant")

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
            # tool result lands against the original call_id, one
            # resume turn is requested, and a second sweep delivers
            # nothing more.
            self.assertEqual(restarted._deliver_fired(), 1)
            messages = self.chat_store.list_messages(chat_id)
            self.assertEqual(len(messages), 2)
            self.assertEqual(messages[0]["role"], "assistant")
            self.assertEqual(messages[1]["role"], "tool")
            self.assertEqual(messages[1]["tool_call_id"], call_id)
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
        self.flush_seed_events()
        sub_id = self.subscribe(chat_id, "goal", card["id"], "done")
        self.park_watch_call(chat_id, sub_id, "goal", card["id"], "done")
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
        # No second tool result, no second resume.
        self.assertEqual(len(self.chat_store.list_messages(chat_id)), 2)
        self.assertEqual(len(self.resume_calls), 1)

    # -- the delivery-replay regression (the loop scenario) ----------------------

    def test_repeated_sweeps_deliver_fired_subscription_exactly_once(self):
        # The replay loop regression: a fired subscription is
        # delivered exactly once across repeated sweeps. The old
        # chat-tail heuristic flipped back to "not delivered" as soon
        # as any later message landed, and the replayed result (no
        # dangling watch call to attach to) could never satisfy the
        # check — an infinite delivery loop fed by its own
        # deliveries. The recorded marker (``delivered_at``) plus the
        # whole-array call_id scan end the loop.
        chat_id = self.make_chat()
        card = self.make_card()
        self.flush_seed_events()
        call_id = "watch_%08x" % 1
        sub_id = self.subscribe(chat_id, "goal", card["id"], "done",
                                call_id=call_id)
        self.park_watch_call(chat_id, sub_id, "goal", card["id"], "done",
                             call_id=call_id)
        self.store.move_card(card["id"], "done", reason="scheduler")
        events_log.publish_transition(events_log.GOAL_TRANSITION_TOPIC,
                                      {"cardId": card["id"]})
        self.assertEqual(self.consume(), 1)
        self.assertTrue(self.wait_for(lambda: self.resume_calls))
        self.assertTrue(self.wait_for_turn_end(chat_id))
        # The delivery is recorded on the row.
        self.assertIsNotNone(self.subscription(sub_id)["delivered_at"])

        # A later message lands in the chat (the tail heuristic's
        # poison): the verdict must not depend on the chat tail.
        self.chat_store.add_message(chat_id, "user", "thanks")

        # Repeated sweeps and replays deliver nothing more: exactly
        # one "Watch fired" result, exactly one resume turn.
        for _ in range(3):
            self.assertEqual(self.dispatcher.sweep(), 0)
            self.assertEqual(self.dispatcher._deliver_fired(), 0)
        messages = self.chat_store.list_messages(chat_id)
        results = [m for m in messages if m["role"] == "tool"]
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["tool_call_id"], call_id)
        self.assertEqual(self.resume_calls, [chat_id])

    # -- the serialization test ---------------------------------------------------

    def test_notification_mid_turn_is_queued_and_delivered_in_order(self):
        chat_id = self.make_chat()
        card_a = self.make_card("A")
        card_b = self.make_card("B")
        self.flush_seed_events()
        sub_a = self.subscribe(chat_id, "goal", card_a["id"], "done")
        sub_b = self.subscribe(chat_id, "goal", card_b["id"], "done")
        # Both parked turns: each chat history carries its dangling
        # watch call (the engine parks one turn per watch call).
        call_a = self.park_watch_call(chat_id, sub_a, "goal",
                                      card_a["id"], "done")
        call_b = self.park_watch_call(chat_id, sub_b, "goal",
                                      card_b["id"], "done")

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

        # Watch-parking shape: both parked calls are stored first (the
        # engine parks them), then the two tool results append in
        # fire order — each against its own original parked call_id.
        # The results are the last two messages; assert by
        # tool_call_id membership, not interleaved positions.
        messages = self.chat_store.list_messages(chat_id)
        self.assertEqual(len(messages), 4)
        self.assertEqual(messages[0]["role"], "assistant")
        self.assertEqual(messages[1]["role"], "assistant")
        self.assertEqual(messages[2]["role"], "tool")
        self.assertEqual(messages[3]["role"], "tool")
        self.assertEqual(messages[0]["tool_calls"][0]["id"], call_a)
        self.assertEqual(messages[1]["tool_calls"][0]["id"], call_b)
        self.assertEqual(messages[2]["tool_call_id"], call_a)
        self.assertEqual(messages[3]["tool_call_id"], call_b)
        self.assertIn("A", messages[2]["content"])
        self.assertIn("B", messages[3]["content"])

    # -- the coalescing test --------------------------------------------------------

    def test_three_goals_of_one_feature_fire_once_each(self):
        chat_id = self.make_chat()
        feature = self.make_feature()
        cards = [self.make_card("G%d" % i, feature_id=feature["id"])
                 for i in range(3)]
        self.flush_seed_events()
        # One subscription per goal (the same chat watches all three).
        sub_ids = [self.subscribe(chat_id, "goal", card["id"], "done")
                   for card in cards]
        # One parked call per subscription (the engine parks each).
        call_ids = [self.park_watch_call(chat_id, sub_id, "goal",
                                         card["id"], "done")
                    for sub_id, card in zip(sub_ids, cards, strict=False)]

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
        self.assertEqual(len(messages), 6)  # 3 parked calls + 3 results
        # Watch-parking shape: the three parked calls are stored first, the
        # three results append after them in fire order — assert by
        # tool_call_id membership, not interleaved positions.
        self.assertEqual([m["role"] for m in messages],
                         ["assistant"] * 3 + ["tool"] * 3)
        self.assertEqual([m["tool_calls"][0]["id"] for m in messages[:3]],
                         call_ids)
        # Every result answers its own original parked call, in fire
        # order.
        self.assertEqual([m["tool_call_id"] for m in messages[3:]],
                         call_ids)
        self.assertTrue(self.wait_for(lambda: len(self.resume_calls) == 3))
        self.assertTrue(self.wait_for_turn_end(chat_id))

    # -- the expiry test -------------------------------------------------------------

    def test_chat_deleted_before_delivery_expires_subscription(self):
        chat_id = self.make_chat()
        card = self.make_card()
        self.flush_seed_events()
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
        self.flush_seed_events()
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
        self.flush_seed_events()
        sub_id = self.subscribe(chat_id, "goal", card["id"], "done")
        self.park_watch_call(chat_id, sub_id, "goal", card["id"], "done")

        # A manual DB move: no hook event is published at all.
        with self.store._board() as conn:  # noqa: SLF001
            conn.execute("UPDATE cards SET column = 'done' WHERE id = ?",
                         (card["id"],))

        # The hook path finds nothing...
        self.assertEqual(self.consume(), 0)
        self.assertEqual(self.subscription(sub_id)["status"],
                         watch_support.STATUS_PENDING)
        # ...but the sweep backstop fires the subscription; the
        # delivery replay in the same pass sees the result already
        # appended by the fire path (1 fire, 0 replay deliveries).
        self.assertEqual(self.dispatcher.sweep(), 1)
        self.assertEqual(self.subscription(sub_id)["status"],
                         watch_support.STATUS_FIRED)
        self.assertTrue(self.wait_for(lambda: self.resume_calls))
        self.assertTrue(self.wait_for_turn_end(chat_id))

    def test_sweep_expires_deleted_target(self):
        chat_id = self.make_chat()
        card = self.make_card()
        self.flush_seed_events()
        sub_id = self.subscribe(chat_id, "goal", card["id"], "done")
        self.store.delete_card(card["id"])
        self.assertEqual(self.dispatcher.sweep(), 0)
        self.assertEqual(self.subscription(sub_id)["status"],
                         watch_support.STATUS_EXPIRED)

    # -- the board-channel hook path ---------------------------------------------

    def test_board_channel_card_moved_fires_subscription(self):
        # Regression: the board-channel producers stamp the
        # event type into the payload (the durable row stores only
        # (channel, payload)), so the dispatcher's board-channel
        # branch matches. Published through the real producer path
        # (board_api._common._publish_board -> the default log).
        from ralphman.board_api._common import _publish_board

        chat_id = self.make_chat()
        card = self.make_card()
        self.flush_seed_events()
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
