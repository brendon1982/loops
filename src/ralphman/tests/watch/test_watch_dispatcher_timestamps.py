#!/usr/bin/env python3
"""Watch dispatcher tests: timestamps in the delivered tool result.

Split out of ``test_watch_dispatcher.py`` (the module hit the
500-line file-size guardrail). Shares the fixture lifecycle via
``WatchDispatcherFixtureMixin``.

Covers the UTC stamps the delivered tool result must carry: the watch
registration time (not the delivery time — delivery may land long
after registration, e.g. via the sweep backstop), the goal's work
start/finish stamps, the feature record's created/updated, and the
per-transition history times.

Determinism: every asserted timestamp is a stored-row value set
explicitly by the fixtures (via direct SQL on the store connection).
The ``Waited:`` line's anchors are fixed the same way (the fixture
stamps the subscription's ``fired_at`` right after the fire, before
any consumer pass), so the formatter never reads the wall clock and
no clock seam is needed.

Run with:  python -m unittest ralphman.tests.watch.test_watch_dispatcher_timestamps -v
"""

from __future__ import annotations

import os
import sys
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
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from watch_dispatcher_helpers import WatchDispatcherFixtureMixin  # noqa: E402


def _utc(epoch: float) -> str:
    """The deterministic UTC rendering of a stored unix timestamp."""
    return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(epoch))


class WatchDispatcherTimestampsTest(WatchDispatcherFixtureMixin, unittest.TestCase):

    def test_delivered_result_carries_utc_timestamps(self):
        # Every timestamp the agent needs is in the delivered tool
        # result: the watch registration time (not the delivery time —
        # delivery may land long after registration), the goal's work
        # start/end stamps, and per-transition history times. All UTC.
        fixed_sub_created = 1700000000.0
        fixed_started = 1700000100.0
        fixed_finished = 1700000200.0
        fixed_moved = 1700000300.0
        chat_id = self.make_chat()
        card = self.make_card()
        self.flush_seed_events()
        sub_id = self.subscribe(chat_id, "goal", card["id"], "done")
        self.park_watch_call(chat_id, sub_id, "goal", card["id"], "done")
        # Deterministic stored timestamps: the registration time and
        # the work start/finish are fixture-set (no wall-clock read).
        with self.store._board() as conn:  # noqa: SLF001
            conn.execute(
                "UPDATE watch_subscriptions SET created = ? WHERE id = ?",
                (fixed_sub_created, sub_id))
            conn.execute(
                "UPDATE cards SET started_at = ?, finished_at = ? "
                "WHERE id = ?",
                (fixed_started, fixed_finished, card["id"]))

        self.store.move_card(card["id"], "done", reason="scheduler")
        # Stamp the transition history row deterministically.
        with self.store._board() as conn:  # noqa: SLF001
            conn.execute(
                "UPDATE card_history SET created = ? "
                "WHERE card_id = ? AND to_column = 'done' "
                "AND reason = 'scheduler'",
                (fixed_moved, card["id"]))
        events_log.publish_transition(events_log.GOAL_TRANSITION_TOPIC,
                                      {"cardId": card["id"]})
        self.assertEqual(self.consume(), 1)

        messages = self.chat_store.list_messages(chat_id)
        result = messages[-1]["content"]
        self.store.move_card(card["id"], "done", reason="scheduler")
        # Stamp the transition history row deterministically.
        with self.store._board() as conn:  # noqa: SLF001
            conn.execute(
                "UPDATE card_history SET created = ? "
                "WHERE card_id = ? AND to_column = 'done' "
                "AND reason = 'scheduler'",
                (fixed_moved, card["id"]))
        events_log.publish_transition(events_log.GOAL_TRANSITION_TOPIC,
                                      {"cardId": card["id"]})
        self.assertEqual(self.consume(), 1)

        messages = self.chat_store.list_messages(chat_id)
        result = messages[-1]["content"]
        # The header states UTC once for the whole result.
        self.assertIn("(all times UTC)", result)
        # The registration time renders inside the Waited line's
        # parentheses (the standalone registration line is gone) —
        # the stored registration time, not the (wall-clock) delivery
        # time. The line's fire anchor is stamped by the fire itself
        # (wall clock), so only the registration anchor is asserted.
        self.assertIn("Waited:", result)
        self.assertIn("registered %s" % _utc(fixed_sub_created), result)
        self.assertNotIn("Watch registered:", result)
        self.assertNotIn("(UTC)", result)
        # The work start/finish stamps render from the target record.
        self.assertIn("Started: %s" % _utc(fixed_started), result)
        self.assertIn("Finished: %s" % _utc(fixed_finished), result)
        # The history rows carry per-transition times (UTC per header).
        self.assertIn("Recent history:", result)
        self.assertIn(
            "- todo -> done (scheduler) at=%s" % _utc(fixed_moved), result)
        self.assertTrue(self.wait_for(lambda: self.resume_calls))
        self.assertTrue(self.wait_for_turn_end(chat_id))

    def test_delivered_feature_result_carries_timestamps(self):
        # The feature branch renders created/updated from the feature
        # record and the history ``at=`` times.
        chat_id = self.make_chat()
        feature = self.make_feature()
        self.flush_seed_events()
        sub_id = self.subscribe(chat_id, "feature", feature["id"],
                                "complete")
        self.park_watch_call(chat_id, sub_id, "feature", feature["id"],
                             "complete")
        self.store.update_feature(feature["id"], status="complete")
        with self.store._board() as conn:  # noqa: SLF001
            feature_created, feature_updated = conn.execute(
                "SELECT created, updated FROM features WHERE id = ?",
                (feature["id"],)).fetchone()
            hist_created = conn.execute(
                "SELECT created FROM card_history WHERE card_id = ? "
                "ORDER BY id DESC LIMIT 1", (feature["id"],)).fetchone()[0]
        events_log.publish_transition(events_log.FEATURE_TRANSITION_TOPIC,
                                      {"featureId": feature["id"]})
        self.assertEqual(self.consume(), 1)

        messages = self.chat_store.list_messages(chat_id)
        result = messages[-1]["content"]
        self.assertIn("(all times UTC)", result)
        self.assertIn("Created: %s" % _utc(feature_created), result)
        self.assertIn("Updated: %s" % _utc(feature_updated), result)
        self.assertIn("- running -> complete", result)
        self.assertIn(" at=%s" % _utc(hist_created), result)
        self.assertTrue(self.wait_for(lambda: self.resume_calls))
        self.assertTrue(self.wait_for_turn_end(chat_id))


if __name__ == "__main__":
    unittest.main()
