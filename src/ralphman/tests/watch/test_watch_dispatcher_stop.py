#!/usr/bin/env python3
"""Watch dispatcher tests: chat-level stop + orphan sweep.

Split out of ``test_watch_dispatcher.py`` (the module hit the 500-line
file-size guardrail). Shares the fixture lifecycle via
``WatchDispatcherFixtureMixin`` — including the per-test isolation of
the turn manager's stop-flag seam (repointed at the test's chat store).

The chat engine is never invoked: the resume entry point is injected as
a fake (``resume_fn``), and the turn manager is the real one.

Run with:  python -m unittest ralphman.tests.watch.test_watch_dispatcher_stop -v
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


class WatchDispatcherStopTest(WatchDispatcherFixtureMixin, unittest.TestCase):

    # -- the chat-level stop flag ------------------------------------------------

    def test_fired_subscription_not_delivered_while_stop_flag_set(self):
        # The user stopped the chat before the watch fired: the
        # subscription still fires (the condition is authoritative),
        # but the notification is NOT delivered — no tool result, no
        # resume turn. The subscription stays ``fired``: the sweep's
        # delivery replay re-delivers it once the flag is cleared.
        chat_id = self.make_chat()
        card = self.make_card()
        self.flush_seed_events()
        sub_id = self.subscribe(chat_id, "goal", card["id"], "done")
        call_id = self.park_watch_call(chat_id, sub_id, "goal",
                                       card["id"], "done")
        turn_manager_module.manager.set_stop(chat_id)

        self.store.move_card(card["id"], "done", reason="scheduler")
        events_log.publish_transition(events_log.GOAL_TRANSITION_TOPIC,
                                      {"cardId": card["id"]})
        self.assertEqual(self.consume(), 1)

        # The subscription fired, but nothing was delivered.
        self.assertEqual(self.subscription(sub_id)["status"],
                         watch_support.STATUS_FIRED)
        self.assertEqual(self.resume_calls, [])
        messages = self.chat_store.list_messages(chat_id)
        self.assertEqual(len(messages), 1)  # only the parked call
        self.assertEqual(messages[0]["role"], "assistant")

        # The user clears the flag (an explicit user action): the
        # sweep's replay delivers the fired subscription exactly once.
        turn_manager_module.manager.clear_stop(chat_id)
        self.assertEqual(self.dispatcher._deliver_fired(), 1)
        messages = self.chat_store.list_messages(chat_id)
        self.assertEqual(len(messages), 2)
        self.assertEqual(messages[1]["role"], "tool")
        self.assertEqual(messages[1]["tool_call_id"], call_id)
        self.assertTrue(self.wait_for(lambda: self.resume_calls))
        self.assertEqual(self.resume_calls, [chat_id])
        self.assertTrue(self.wait_for_turn_end(chat_id))
        # A second replay delivers nothing more.
        self.assertEqual(self.dispatcher._deliver_fired(), 0)
        self.assertEqual(len(self.resume_calls), 1)

    def test_queued_notification_dropped_when_stop_set_during_turn(self):
        # The user stops the chat while a turn is in flight and a
        # notification is queued: when the turn ends the drain drops
        # the queue (no resume turn). The subscription stays ``fired``.
        chat_id = self.make_chat()
        card = self.make_card()
        self.flush_seed_events()
        sub_id = self.subscribe(chat_id, "goal", card["id"], "done")
        self.park_watch_call(chat_id, sub_id, "goal", card["id"], "done")

        gate = threading.Event()
        self.start_blocking_turn(chat_id, gate)
        self.store.move_card(card["id"], "done", reason="scheduler")
        events_log.publish_transition(events_log.GOAL_TRANSITION_TOPIC,
                                      {"cardId": card["id"]})
        self.assertEqual(self.consume(), 1)
        self.assertEqual(self.subscription(sub_id)["status"],
                         watch_support.STATUS_FIRED)

        # The user stops the chat, then the turn completes.
        turn_manager_module.manager.set_stop(chat_id)
        gate.set()
        self.assertTrue(self.wait_for_turn_end(chat_id))
        time.sleep(0.1)
        self.assertEqual(self.resume_calls, [])
        # Only the parked call is stored: the queued result was dropped.
        self.assertEqual(len(self.chat_store.list_messages(chat_id)), 1)

    def test_sweep_does_not_evaluate_pending_subs_of_stopped_chat(self):
        # The user stopped the chat: the sweep must not fire its
        # pending subscriptions even when the condition is satisfied
        # (a fired condition would otherwise deliver a resume turn the
        # user just stopped). They stay pending and are re-evaluated
        # on a later sweep once the flag is cleared.
        chat_id = self.make_chat()
        card = self.make_card()
        self.flush_seed_events()
        sub_id = self.subscribe(chat_id, "goal", card["id"], "done")
        self.park_watch_call(chat_id, sub_id, "goal", card["id"], "done")
        self.store.move_card(card["id"], "done", reason="scheduler")
        turn_manager_module.manager.set_stop(chat_id)

        # The sweep skips the stopped chat's pending subscription.
        self.assertEqual(self.dispatcher.sweep(), 0)
        self.assertEqual(self.subscription(sub_id)["status"],
                         watch_support.STATUS_PENDING)
        self.assertEqual(self.resume_calls, [])

        # The flag clears: the next sweep fires the subscription.
        turn_manager_module.manager.clear_stop(chat_id)
        self.assertEqual(self.dispatcher.sweep(), 1)
        self.assertEqual(self.subscription(sub_id)["status"],
                         watch_support.STATUS_FIRED)
        self.assertTrue(self.wait_for(lambda: self.resume_calls))
        self.assertTrue(self.wait_for_turn_end(chat_id))

    # -- the delivery-replay verdict (record, not snapshot) -----------------------

    def test_legacy_fired_row_with_result_in_chat_is_not_redelivered(self):
        # Legacy path: a fired row with NULL ``call_id`` and NULL
        # ``delivered_at`` (registered before the delivery columns
        # existed) whose result is already in the chat is not
        # re-delivered. The call is inferred from the subscription's
        # target_id (a watch call in the chat's assistant messages
        # whose arguments reference the target), and the whole-array
        # scan finds the result answering it.
        chat_id = self.make_chat()
        card = self.make_card()
        self.flush_seed_events()
        # No call_id on the subscription: the legacy shape.
        sub_id = self.subscribe(chat_id, "goal", card["id"], "done")
        self.park_watch_call(chat_id, sub_id, "goal",
                             card["id"], "done")
        self.store.move_card(card["id"], "done", reason="scheduler")
        events_log.publish_transition(events_log.GOAL_TRANSITION_TOPIC,
                                      {"cardId": card["id"]})
        self.assertEqual(self.consume(), 1)
        self.assertTrue(self.wait_for(lambda: self.resume_calls))
        self.assertTrue(self.wait_for_turn_end(chat_id))
        # Simulate the legacy row: the marker write never happened.
        with self.store._board() as conn:  # noqa: SLF001
            conn.execute(
                "UPDATE watch_subscriptions SET call_id = NULL, "
                "delivered_at = NULL WHERE id = ?", (sub_id,))
        self.assertEqual(self.dispatcher._deliver_fired(), 0)
        self.assertEqual(len(self.chat_store.list_messages(chat_id)), 2)
        self.assertEqual(self.resume_calls, [chat_id])

    def test_crash_window_call_id_scan_prevents_redelivery(self):
        # Crash window: the result was appended but ``delivered_at``
        # was not yet set (the process died between the two). The
        # next replay recognises the delivery via the whole-array
        # call_id scan and does not re-deliver.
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
        # The crash: the marker write is lost, the result is not.
        with self.store._board() as conn:  # noqa: SLF001
            conn.execute(
                "UPDATE watch_subscriptions SET delivered_at = NULL "
                "WHERE id = ?", (sub_id,))
        self.assertEqual(self.dispatcher._deliver_fired(), 0)
        self.assertEqual(len(self.chat_store.list_messages(chat_id)), 2)
        self.assertEqual(self.resume_calls, [chat_id])

    # -- the orphan sweep backstop ------------------------------------------------

    def test_sweep_cancels_orphan_pending_subscription(self):
        # Lazy backstop: a pending subscription whose chat no longer
        # exists (an orphan created by a path that bypassed
        # delete_chat) is cancelled at sweep time — it must not sit
        # pending forever and fire into a deleted chat.
        chat_id = self.make_chat()
        card = self.make_card()
        self.flush_seed_events()
        sub_id = self.subscribe(chat_id, "goal", card["id"], "done")
        self.chat_store.delete_chat(chat_id)

        self.assertEqual(self.dispatcher.sweep(), 0)
        self.assertEqual(self.subscription(sub_id)["status"],
                         watch_support.STATUS_CANCELLED)

    def test_sweep_leaves_live_chats_pending_subs_alone(self):
        # The orphan cancel must not touch the subscriptions of live
        # chats: a satisfied condition still fires normally.
        live_chat = self.make_chat()
        orphan_chat = self.make_chat()
        card = self.make_card()
        live_sub = self.subscribe(live_chat, "goal", card["id"], "done")
        orphan_sub = self.subscribe(orphan_chat, "goal", card["id"], "done")
        self.park_watch_call(live_chat, live_sub, "goal", card["id"], "done")
        self.chat_store.delete_chat(orphan_chat)

        # The orphan is cancelled; the live chat's subscription is
        # still pending (the condition is not satisfied yet — the
        # card sits in 'todo').
        self.assertEqual(self.dispatcher.sweep(), 0)
        self.assertEqual(self.subscription(live_sub)["status"],
                         watch_support.STATUS_PENDING)
        self.assertEqual(self.subscription(orphan_sub)["status"],
                         watch_support.STATUS_CANCELLED)

        # The condition is satisfied: the live chat's subscription
        # fires; the cancelled orphan is never re-evaluated.
        self.store.move_card(card["id"], "done", reason="scheduler")
        self.assertEqual(self.dispatcher.sweep(), 1)
        self.assertEqual(self.subscription(live_sub)["status"],
                         watch_support.STATUS_FIRED)
        self.assertEqual(self.subscription(orphan_sub)["status"],
                         watch_support.STATUS_CANCELLED)
        self.assertTrue(self.wait_for(lambda: self.resume_calls))
        self.assertEqual(self.resume_calls, [live_chat])
        self.assertTrue(self.wait_for_turn_end(live_chat))

    def test_sweep_keeps_pending_sub_when_chat_read_is_broken(self):
        # A broken catalogue read must NOT cancel a live subscription:
        # only a confirmed ChatNotFoundError counts as gone.
        chat_id = self.make_chat()
        card = self.make_card()
        self.flush_seed_events()
        sub_id = self.subscribe(chat_id, "goal", card["id"], "done")

        original = self.dispatcher.chat_store.get_chat

        def broken_get(cid):
            raise RuntimeError("catalogue read exploded")

        self.dispatcher.chat_store.get_chat = broken_get
        try:
            # The broken read counts as alive: the subscription is
            # NOT cancelled (the sweep's fire path is unaffected).
            self.assertEqual(self.dispatcher.sweep(), 0)
            self.assertEqual(self.subscription(sub_id)["status"],
                             watch_support.STATUS_PENDING)
        finally:
            self.dispatcher.chat_store.get_chat = original

        # The read works again: the subscription is still pending and
        # fires normally once the condition is satisfied. The sweep
        # counts the fire only: the fire path delivers the
        # notification inline and records the delivery marker, so the
        # replay in the same pass correctly delivers nothing more
        # (exactly-once delivery — the old tail heuristic used to
        # miss the inline delivery and double-deliver).
        self.store.move_card(card["id"], "done", reason="scheduler")
        self.assertEqual(self.dispatcher.sweep(), 1)
        self.assertEqual(self.subscription(sub_id)["status"],
                         watch_support.STATUS_FIRED)
        self.assertTrue(self.wait_for(lambda: self.resume_calls))
        self.assertTrue(self.wait_for_turn_end(chat_id))


if __name__ == "__main__":
    unittest.main()
