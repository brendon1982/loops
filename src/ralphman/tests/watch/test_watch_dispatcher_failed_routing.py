#!/usr/bin/env python3
"""Watch dispatcher tests: eager parent-feature evaluation on failure.

When a card event lands and the card (re-read from the store, never
trusted from the payload) is now in ``failed``, the dispatcher also
evaluates the card's parent feature eagerly — the failure moment
reaches the feature watch without waiting for the sweep backstop.
Only ``failed`` triggers the extra evaluation; the extra evaluation is
best-effort (never raises into the consumer loop) and idempotent (the
conditional fire UPDATE, so eager + sweep never double-fires).

Covers:
* (a) a failed card's event fires the parent's pending feature
  subscription (flag-aware predicate) through the hook path;
* (b) a ``done`` card event does NOT evaluate the parent feature;
* (c) an unresolvable card degrades without raising — the row is
  still handled and the parent evaluation never escapes;
* (d) evaluating the feature twice (eager hook + sweep backstop)
  fires the subscription exactly once.

Shared fixture lifecycle via ``WatchDispatcherFixtureMixin``: real
``BoardStore``/``ChatStore`` in temp dirs (never ``ralphman/data/``),
fake resume entry point, network guard installed.

Run with:  python -m unittest
    ralphman.tests.watch.test_watch_dispatcher_failed_routing -v
"""

from __future__ import annotations

import os
import sys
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
from ralphman.events_log import contract  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from watch_dispatcher_helpers import WatchDispatcherFixtureMixin  # noqa: E402
from tools.feature_board import watch_support  # noqa: E402


class WatchDispatcherFailedRoutingTest(WatchDispatcherFixtureMixin,
                                       unittest.TestCase):

    def _flag_feature(self, feature_id: str) -> None:
        # The same write the card move performs atomically: the flag
        # is set, the status stays 'running' (the flag-aware
        # predicate fires 'attention' on the flag alone).
        self.store.update_feature(feature_id, needs_attention=1)
        self.assertTrue(self.store.get_feature(feature_id)["needs_attention"])

    def _move_failed(self, card: dict, feature_id: str) -> None:
        """Drive the card to failed the way the scheduler does."""
        self.store.move_card(card["id"], "failed", reason="scheduler",
                             flag_feature_attention=feature_id)

    def _publish_hook_pair(self, card: dict) -> None:
        """The scheduler's two-event lifecycle publish for one move."""
        events_log.publish(events_log.BOARD_CHANNEL, "card_moved",
                           contract.make_card_moved(self.store.get_card(
                               card["id"])))
        events_log.publish_transition(
            events_log.GOAL_TRANSITION_TOPIC,
            contract.make_goal_transition(card["id"]))

    # -- scenario (a): the failure reaches the feature watch eagerly ----

    def test_failed_card_fires_feature_subscription_via_hook_path(self):
        chat_id = self.make_chat()
        feature = self.make_feature(status="running")
        card = self.make_card(feature_id=feature["id"])
        self.flush_seed_events()
        goal_sub = self.subscribe(chat_id, "goal", card["id"], "failed")
        feature_sub = self.subscribe(chat_id, "feature", feature["id"],
                                     "attention")
        self.park_watch_call(chat_id, goal_sub, "goal", card["id"],
                             "failed")
        self.park_watch_call(chat_id, feature_sub, "feature",
                             feature["id"], "attention")

        self._move_failed(card, feature["id"])
        self._publish_hook_pair(card)

        # One consumer pass evaluates the hook pair (the board
        # card_moved row + the goal transition row — both acked): the
        # goal subscription fires AND the parent feature fires eagerly
        # — no sweep involved.
        self.assertEqual(self.consume(), 2)
        self.assertEqual(self.subscription(goal_sub)["status"],
                         watch_support.STATUS_FIRED)
        self.assertEqual(self.subscription(feature_sub)["status"],
                         watch_support.STATUS_FIRED)
        # Both subscriptions' results answered their parked calls,
        # and one resume turn was requested per subscription.
        messages = self.chat_store.list_messages(chat_id)
        tool_calls = [m["tool_call_id"] for m in messages
                      if m["role"] == "tool"]
        self.assertEqual(len(tool_calls), 2)
        self.assertTrue(self.wait_for(lambda: len(self.resume_calls) == 2))
        self.assertTrue(self.wait_for_turn_end(chat_id))

    def test_board_channel_card_moved_on_failed_fires_feature(self):
        # Same eager routing on the board channel's card record event.
        chat_id = self.make_chat()
        feature = self.make_feature(status="running")
        card = self.make_card(feature_id=feature["id"])
        self.flush_seed_events()
        feature_sub = self.subscribe(chat_id, "feature", feature["id"],
                                     "attention")
        self.park_watch_call(chat_id, feature_sub, "feature",
                             feature["id"], "attention")

        self._move_failed(card, feature["id"])
        events_log.publish(events_log.BOARD_CHANNEL, "card_moved",
                           contract.make_card_moved(
                               self.store.get_card(card["id"])))

        self.assertEqual(self.consume(), 1)
        self.assertEqual(self.subscription(feature_sub)["status"],
                         watch_support.STATUS_FIRED)
        self.assertTrue(self.wait_for(lambda: self.resume_calls))
        self.assertTrue(self.wait_for_turn_end(chat_id))

    # -- scenario (b): only 'failed' triggers the extra evaluation -------

    def test_done_card_does_not_evaluate_parent_feature(self):
        chat_id = self.make_chat()
        feature = self.make_feature(status="running")
        card = self.make_card(feature_id=feature["id"])
        self.flush_seed_events()
        goal_sub = self.subscribe(chat_id, "goal", card["id"], "done",
                                  call_id="watch_done_goal")
        # 'complete' must NOT fire on a running feature: if the done
        # card event wrongly evaluated the parent feature, this
        # pending subscription would fire — asserted below via the
        # pending status and the absent tool result.
        feature_sub = self.subscribe(chat_id, "feature", feature["id"],
                                     "complete",
                                     call_id="watch_done_feature")
        self.park_watch_call(chat_id, feature_sub, "feature",
                             feature["id"], "complete",
                             call_id="watch_done_feature")

        self.store.move_card(card["id"], "done", reason="scheduler")
        self._publish_hook_pair(card)

        self.assertEqual(self.consume(), 2)
        self.assertEqual(self.subscription(goal_sub)["status"],
                         watch_support.STATUS_FIRED)
        self.assertEqual(self.subscription(feature_sub)["status"],
                         watch_support.STATUS_PENDING)
        # Only the goal result was delivered — identified by its
        # content, since delivery may attach it to any dangling watch
        # call in the chat. The pending status above proves the
        # feature subscription never fired.
        messages = self.chat_store.list_messages(chat_id)
        results = [m for m in messages if m["role"] == "tool"]
        self.assertEqual(len(results), 1)
        self.assertIn("Watch fired: goal", results[0]["content"])
        self.assertTrue(self.wait_for(lambda: self.resume_calls))
        self.assertEqual(self.resume_calls, [chat_id])
        self.assertTrue(self.wait_for_turn_end(chat_id))

    # -- scenario (c): the extra evaluation never breaks the contract ----

    def test_unresolvable_card_degrades_without_raising(self):
        # The card id decodes fine but the card row is gone: the
        # authoritative re-read fails. The row must still be handled
        # (acked, not retried/dead-lettered) — the parent-feature
        # miss is a best-effort debug log, never an escape.
        self.make_chat()
        feature = self.make_feature(status="running")
        card = self.make_card(feature_id=feature["id"])
        self.flush_seed_events()
        card_id = card["id"]
        self.store.delete_card(card_id)
        # An event referencing the vanished card (payload carries the
        # stale record — the authoritative re-read still finds it gone).
        events_log.publish_transition(
            events_log.GOAL_TRANSITION_TOPIC,
            {"cardId": card_id})
        self.assertEqual(self.consume(), 1)
        # Nothing fired, nothing raised; the cursor advanced past the
        # row (a second pass finds no work).
        self.assertEqual(self.dispatcher.evaluate_feature(feature["id"]), 0)
        self.assertEqual(self.consume(), 0)

    def test_failed_card_without_feature_id_degrades(self):
        # A failed card whose record carries no feature id: no parent
        # to evaluate, no raise, the row is still handled.
        self.make_chat()
        feature = self.make_feature(status="running")
        card = self.make_card(feature_id=feature["id"])
        self.flush_seed_events()
        with self.store._board() as conn:  # noqa: SLF001
            conn.execute("UPDATE cards SET feature_id = NULL WHERE id = ?",
                         (card["id"],))
        self.store.move_card(card["id"], "failed", reason="scheduler")
        events_log.publish_transition(
            events_log.GOAL_TRANSITION_TOPIC,
            {"cardId": card["id"]})
        self.assertEqual(self.consume(), 1)
        # The feature was never evaluated (no subscription fires).
        self.assertEqual(self.dispatcher.evaluate_feature(feature["id"]), 0)

    # -- scenario (d): eager + sweep fire exactly once ----------------------

    def test_eager_and_sweep_fire_the_feature_exactly_once(self):
        chat_id = self.make_chat()
        feature = self.make_feature(status="running")
        card = self.make_card(feature_id=feature["id"])
        self.flush_seed_events()
        feature_sub = self.subscribe(chat_id, "feature", feature["id"],
                                     "attention")
        self.park_watch_call(chat_id, feature_sub, "feature",
                             feature["id"], "attention")

        self._move_failed(card, feature["id"])
        self._publish_hook_pair(card)

        # The eager hook path fires the subscription.
        self.assertEqual(self.consume(), 2)
        self.assertEqual(self.subscription(feature_sub)["status"],
                         watch_support.STATUS_FIRED)
        self.assertTrue(self.wait_for(lambda: self.resume_calls))
        self.assertTrue(self.wait_for_turn_end(chat_id))
        delivered = len(self.chat_store.list_messages(chat_id))

        # The sweep backstop re-evaluates the SAME still-failed
        # feature: authoritative state unchanged, but the conditional
        # fire UPDATE matches nothing — no second fire, no second
        # tool result, no second resume.
        self.assertEqual(self.dispatcher.evaluate_feature(feature["id"]), 0)
        self.assertEqual(self.dispatcher.sweep(), 0)
        self.assertEqual(len(self.chat_store.list_messages(chat_id)),
                         delivered)
        self.assertEqual(self.resume_calls, [chat_id])


if __name__ == "__main__":
    unittest.main()
