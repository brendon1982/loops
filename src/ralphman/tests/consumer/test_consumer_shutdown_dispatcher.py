#!/usr/bin/env python3
"""Dispatcher drain tests.

Shutdown with a pending notification leaves the subscription in a
recoverable state and the process exits bounded.

Run with:  python -m unittest ralphman.tests.consumer.test_consumer_shutdown_dispatcher -v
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
from consumer_shutdown_helpers import ConsumerShutdownTestBase  # noqa: E402


# ---------------------------------------------------------------------------
# 1. Dispatcher drain: shutdown with a pending notification leaves the
#    subscription in a recoverable state and the process exits bounded.
# ---------------------------------------------------------------------------

class DispatcherDrainTest(ConsumerShutdownTestBase):
    def test_shutdown_with_pending_notification_leaves_recoverable_state(
            self):
        chat_id = self.make_chat()
        card = self.make_card()
        sub_id = self.subscribe(chat_id, "goal", card["id"], "done")
        # Deterministic fire-without-delivery: the consumer thread is
        # blocked inside ``_evaluate_event`` (the subscription is
        # already ``fired`` but the notification pair has not been
        # appended yet) when shutdown lands. This is the exact
        # mid-delivery window the startup replay owns — no race with
        # the consumer thread's poll loop.
        entered = threading.Event()
        gate = threading.Event()
        orig_evaluate = self.dispatcher._evaluate_event

        def blocking_evaluate(row):
            entered.set()
            gate.wait(5.0)
            orig_evaluate(row)

        self.dispatcher._evaluate_event = blocking_evaluate
        self.dispatcher.start()
        self.assertTrue(self.wait_for(lambda: self.dispatcher.is_running))
        # The goal reaches 'done' while the dispatcher is mid-poll: the
        # durable event is published, then shutdown lands before the
        # consumer thread evaluates it.
        self.store.move_card(card["id"], "done", reason="scheduler")
        # The payload shape comes from the contract module.
        events_log.publish(events_log.GOAL_TRANSITION_TOPIC,
                           "goal.transition",
                           events_log.contract.make_goal_transition(
                               card["id"]))
        self.assertTrue(self.wait_for(lambda: entered.is_set()))
        self.dispatcher.stop(timeout=2.0)
        gate.set()
        self.assertFalse(self.dispatcher.is_running)
        # The subscription is in a recoverable state: either still
        # ``pending`` (the consumer never evaluated it — a restart
        # re-evaluates) or ``fired`` (the startup replay delivers the
        # notification pair exactly once).
        sub = self.subscription(sub_id)
        self.assertIn(sub["status"], ("pending", "fired"))
        if sub["status"] == "fired":
            # Fired-with-replay: the pair is the delivery marker. A
            # restarted dispatcher delivers it exactly once.
            replayed = self.dispatcher._deliver_fired()
            self.assertEqual(replayed, 1)
            self.assertEqual(self.dispatcher._deliver_fired(), 0)

    def test_shutdown_with_in_flight_delivery_exits_bounded(self):
        # A notification whose chat has a turn in flight waits in the
        # per-chat queue; shutdown must still exit within the bounded
        # grace period (the queued pair is re-delivered by the replay
        # on restart — the subscription stays ``fired``).
        chat_id = self.make_chat()
        card = self.make_card()
        sub_id = self.subscribe(chat_id, "goal", card["id"], "done")
        gate = threading.Event()

        def run(turn):
            gate.wait(5.0)
            turn.state = "completed"

        turn_manager_module.manager.start_turn(chat_id, run)
        self.assertTrue(self.wait_for(
            lambda: turn_manager_module.manager.is_running(chat_id)))
        self.dispatcher.start()
        self.assertTrue(self.wait_for(lambda: self.dispatcher.is_running))
        self.store.move_card(card["id"], "done", reason="scheduler")
        # The payload shape comes from the contract module.
        events_log.publish(events_log.GOAL_TRANSITION_TOPIC,
                           "goal.transition",
                           events_log.contract.make_goal_transition(
                               card["id"]))
        self.assertTrue(self.wait_for(
            lambda: self.subscription(sub_id)["status"] == "fired"))
        started = time.monotonic()
        self.dispatcher.stop(timeout=2.0)
        self.assertLess(time.monotonic() - started, 5.0)
        self.assertFalse(self.dispatcher.is_running)
        gate.set()
        turn_manager_module.manager.wait_all(timeout=5.0)
        # Recoverable: fired (the replay re-delivers the queued pair).
        self.assertEqual(self.subscription(sub_id)["status"], "fired")


if __name__ == "__main__":
    unittest.main()
