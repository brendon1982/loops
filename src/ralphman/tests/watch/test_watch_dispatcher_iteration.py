#!/usr/bin/env python3
"""The ``iteration_completed`` condition: the ``goal.iteration`` edge.

The durable iteration-finished event (published by the scheduler's
loop-runner sink wrapper on every ``iteration_finish``) fires pending
``iteration_completed`` subscriptions: the goal-kind rows for the
event's card, the feature-kind rows for the card's parent feature.

The condition is an edge, not a state predicate:

* the pending status is the only check (idempotent ``_fire``);
* the state predicates return False for it (a misrouted call can never
  fire the wrong condition);
* the sweep skips it (re-evaluating by re-reading columns can never
  satisfy it);
* the delivery notification renders from the event context stamped on
  the subscription (identity, iteration number, status, steps).

Run with:  python -m unittest ralphman.tests.watch.test_watch_dispatcher_iteration -v
"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "..", "migrations"))

from ralphman.shared import chat_store_guard, network_guard  # noqa: E402


def setUpModule():
    network_guard.setUpModule()
    chat_store_guard.setUpModule()


def tearDownModule():
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()


import ralphman.events_log  # noqa: E402
events_log = ralphman.events_log  # noqa: F811
from ralphman.events_log import contract  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ralphman.watch_dispatcher.evaluation import ITERATION_COMPLETED  # noqa: E402
from watch_dispatcher_helpers import WatchDispatcherFixtureMixin  # noqa: E402
from tools.feature_board import watch_support  # noqa: E402


class WatchDispatcherIterationTest(WatchDispatcherFixtureMixin,
                                   unittest.TestCase):
    """The goal.iteration consumer: firing, idempotency, sweep, guards."""

    def publish_iteration(self, card_id, iteration=2, status="complete",
                          steps=4):
        """Publish one durable goal.iteration row (contract-built)."""
        events_log.publish_transition(
            events_log.GOAL_ITERATION_TOPIC,
            contract.make_goal_iteration(card_id, iteration, status,
                                         steps))

    def test_goal_kind_subscription_fires_with_event_context(self):
        chat_id = self.make_chat()
        feature = self.make_feature(status="running")
        card = self.make_card(title="Iteration card",
                              feature_id=feature["id"])
        self.flush_seed_events()
        sub_id = self.subscribe(chat_id, "goal", card["id"],
                                ITERATION_COMPLETED)
        self.park_watch_call(chat_id, sub_id, "goal", card["id"],
                             ITERATION_COMPLETED)

        self.publish_iteration(card["id"], iteration=3, status="complete",
                               steps=7)
        self.assertEqual(self.consume(), 1)

        sub = self.subscription(sub_id)
        self.assertEqual(sub["status"], watch_support.STATUS_FIRED)
        self.assertTrue(self.wait_for(lambda: self.resume_calls))
        self.assertTrue(self.wait_for_turn_end(chat_id))
        results = [m for m in self.chat_store.list_messages(chat_id)
                   if m.get("role") == "tool"]
        self.assertEqual(len(results), 1)
        text = results[0]["content"]
        # Goal identity, iteration number, the iteration's status, and
        # the step count — the four facts the condition must carry.
        self.assertIn(card["id"], text)
        self.assertIn("Iteration card", text)
        self.assertIn("Iteration: 3", text)
        self.assertIn("Iteration status: complete", text)
        self.assertIn("Steps: 7", text)

    def test_feature_kind_subscription_fires_for_parent_feature(self):
        chat_id = self.make_chat()
        feature = self.make_feature(status="running")
        card = self.make_card(feature_id=feature["id"])
        self.flush_seed_events()
        sub_id = self.subscribe(chat_id, "feature", feature["id"],
                                ITERATION_COMPLETED)
        self.park_watch_call(chat_id, sub_id, "feature", feature["id"],
                             ITERATION_COMPLETED)

        self.publish_iteration(card["id"])
        self.assertEqual(self.consume(), 1)

        self.assertEqual(self.subscription(sub_id)["status"],
                         watch_support.STATUS_FIRED)
        self.assertTrue(self.wait_for(lambda: self.resume_calls))
        self.assertTrue(self.wait_for_turn_end(chat_id))
        results = [m for m in self.chat_store.list_messages(chat_id)
                   if m.get("role") == "tool"]
        self.assertEqual(len(results), 1)
        self.assertIn(feature["id"], results[0]["content"])
        self.assertIn("Iteration: 2", results[0]["content"])

    def test_featureless_card_fires_only_the_goal_kind(self):
        # No feature row: the goal-kind fire still runs, and the
        # missing parent feature is not an error.
        chat_id = self.make_chat()
        card = self.make_card()
        with self.store._board() as conn:  # noqa: SLF001
            conn.execute("UPDATE cards SET feature_id = NULL WHERE id = ?",
                         (card["id"],))
            conn.execute("COMMIT")
        self.flush_seed_events()
        goal_sub = self.subscribe(chat_id, "goal", card["id"],
                                  ITERATION_COMPLETED)

        self.publish_iteration(card["id"])
        self.assertEqual(self.consume(), 1)
        self.assertEqual(self.subscription(goal_sub)["status"],
                         watch_support.STATUS_FIRED)
        self.assertTrue(self.wait_for(lambda: self.resume_calls))

    def test_duplicate_event_never_double_fires(self):
        # The fire is one conditional UPDATE: a second goal.iteration
        # row for the same subscription fires nothing again.
        chat_id = self.make_chat()
        card = self.make_card()
        self.flush_seed_events()
        sub_id = self.subscribe(chat_id, "goal", card["id"],
                                ITERATION_COMPLETED)

        self.publish_iteration(card["id"], iteration=1)
        self.assertEqual(self.consume(), 1)
        self.assertEqual(self.subscription(sub_id)["status"],
                         watch_support.STATUS_FIRED)
        self.publish_iteration(card["id"], iteration=2)
        self.assertEqual(self.consume(), 1)
        self.assertEqual(self.subscription(sub_id)["status"],
                         watch_support.STATUS_FIRED)
        self.assertTrue(self.wait_for(lambda: self.resume_calls))
        # Exactly one notification delivered for the one fire.
        self.assertTrue(self.wait_for_turn_end(chat_id))
        results = [m for m in self.chat_store.list_messages(chat_id)
                   if m.get("role") == "tool"]
        self.assertEqual(len(results), 1)

    def test_sweep_skips_pending_iteration_subscriptions(self):
        # The sweep re-evaluates by re-reading columns, which can
        # never satisfy the edge condition: the pending row stays
        # pending across sweeps.
        chat_id = self.make_chat()
        card = self.make_card()
        self.flush_seed_events()
        sub_id = self.subscribe(chat_id, "goal", card["id"],
                                ITERATION_COMPLETED)

        self.assertEqual(self.dispatcher.sweep(), 0)
        self.assertEqual(self.subscription(sub_id)["status"],
                         watch_support.STATUS_PENDING)
        # The event path still fires it.
        self.publish_iteration(card["id"])
        self.assertEqual(self.consume(), 1)
        self.assertEqual(self.subscription(sub_id)["status"],
                         watch_support.STATUS_FIRED)

    def test_state_predicates_never_satisfy_the_condition(self):
        # Guard against the 'any' fallthrough: a misrouted state
        # evaluation can never fire the edge condition.
        dispatcher = self.dispatcher
        feature = {"status": "complete", "needs_attention": False}
        for column in ("done", "failed", "wip", "todo"):
            self.assertFalse(
                dispatcher._goal_satisfied(ITERATION_COMPLETED, column))
        self.assertFalse(
            dispatcher._feature_satisfied(ITERATION_COMPLETED, feature))

    def test_non_iteration_conditions_stay_state_evaluated(self):
        # The sibling conditions on the same card are untouched: the
        # iteration event must not fire a 'done' subscription.
        chat_id = self.make_chat()
        card = self.make_card()
        self.flush_seed_events()
        sub_id = self.subscribe(chat_id, "goal", card["id"], "done")

        self.publish_iteration(card["id"])
        self.assertEqual(self.consume(), 1)
        self.assertEqual(self.subscription(sub_id)["status"],
                         watch_support.STATUS_PENDING)


if __name__ == "__main__":
    unittest.main()
