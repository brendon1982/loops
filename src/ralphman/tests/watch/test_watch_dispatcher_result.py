#!/usr/bin/env python3
"""Watch dispatcher tests: the delivered feature fired-result shape.

The delivered path (``DeliveryMixin._format_result``) is the only
formatter the agent ever sees for a feature watch — the parallel
formatter that once lived in ``tools/feature_board/feature_watch.py`` was retired
and its coverage landed here. Shared fixture lifecycle via
``WatchDispatcherFixtureMixin``.

Covers the four scenarios the retired formatter's tests covered,
mapped onto the delivered path:

* record + history + status rendering (the pipeline-run summary has
  no section on the delivered path — asserted as "not rendered");
* bounding of the history rows (``HISTORY_ROWS``);
* the no-history case (the section is simply absent);
* best-effort degradation when the history read fails.

The dispatcher re-reads the feature's authoritative status before
firing, so a vanished feature expires the pending subscription
instead of firing it — that lazy expiry is the delivered-path
equivalent of the retired formatter's vanished-feature degradation.

Run with:  python -m unittest ralphman.tests.watch.test_watch_dispatcher_result -v
"""

from __future__ import annotations

import os
import sys
import unittest
from unittest import mock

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
from ralphman.watch_dispatcher import _common  # noqa: E402
from watch_dispatcher_helpers import WatchDispatcherFixtureMixin  # noqa: E402


class WatchDispatcherFeatureResultTest(WatchDispatcherFixtureMixin, unittest.TestCase):

    def park_subscription(self, chat_id, feature_id):
        """Subscribe + park the dangling watch call; return the sub id."""
        sub_id = self.subscribe(chat_id, "feature", feature_id, "complete")
        self.park_watch_call(chat_id, sub_id, "feature", feature_id,
                             "complete")
        return sub_id

    def last_result(self, chat_id) -> str:
        return self.chat_store.list_messages(chat_id)[-1]["content"]

    def test_feature_result_carries_record_history_and_no_pipeline_section(self):
        # Scenario 1: the record (title, status), the recent history
        # rows, and the registration time render; the pipeline-run
        # summary does not exist on the delivered path.
        chat_id = self.make_chat()
        feature = self.make_feature(title="Alpha", status="running")
        self.flush_seed_events()
        self.park_subscription(chat_id, feature["id"])
        self.store.update_feature(feature["id"], status="complete",
                                  needs_attention=1)
        events_log.publish_transition(events_log.FEATURE_TRANSITION_TOPIC,
                                      {"featureId": feature["id"]})
        self.assertEqual(self.consume(), 1)
        result = self.last_result(chat_id)
        self.assertIn("Watch fired: feature %s" % feature["id"], result)
        self.assertIn("Status: complete", result)
        self.assertIn("Feature: Alpha", result)
        self.assertIn("Needs attention: yes", result)
        # Recent history rows: the status move is recorded.
        self.assertIn("Recent history", result)
        self.assertIn("- running -> complete", result)
        # The registration time renders inside the Waited line.
        self.assertIn("Waited:", result)
        self.assertIn("registered ", result)
        self.assertIn("fired ", result)
        # The goals summary renders: the feature has no goals.
        self.assertNotIn("Goals:", result)
        # No pipeline-run summary section on the delivered path.
        self.assertNotIn("Pipeline runs", result)
        self.assertNotIn("run id=", result)
        self.assertTrue(self.wait_for(lambda: self.resume_calls))
        self.assertTrue(self.wait_for_turn_end(chat_id))

    def test_feature_result_names_the_flag_trigger_when_running(self):
        # The flag-aware predicate: the needs-attention flag fires an
        # 'attention'/'any' watch while the status is still 'running',
        # so the notification names the failed-goal trigger.
        chat_id = self.make_chat()
        feature = self.make_feature(title="Alpha", status="running")
        self.flush_seed_events()
        self.park_subscription(chat_id, feature["id"])
        self.store.update_feature(feature["id"], needs_attention=1)
        # 'attention' condition: the flag satisfies it (status stays
        # 'running'); fired through the direct evaluation seam.
        with self.store._board() as conn:  # noqa: SLF001
            conn.execute(
                "UPDATE watch_subscriptions SET condition = 'attention'")
        self.assertEqual(self.dispatcher.evaluate_feature(feature["id"]), 1)
        result = self.last_result(chat_id)
        self.assertIn("Watch fired: feature %s" % feature["id"], result)
        self.assertIn("Status: running", result)
        self.assertIn("Needs attention: yes", result)
        # The trigger line names the failed-goal cause — not just the
        # flag — while the feature is still running.
        self.assertIn("Trigger: a goal of this feature failed", result)
        self.assertIn("while the feature is still 'running'", result)
        self.assertTrue(self.wait_for(lambda: self.resume_calls))
        self.assertTrue(self.wait_for_turn_end(chat_id))

    def test_feature_result_has_no_trigger_line_on_flag_fires(self):
        # No regression: a flag fire under a terminal-ish status
        # renders no trigger line — only the flag-triggered running
        # case does. (Previously the scenario was a fire caused by the
        # 'attention' status itself; the status is retired, so the
        # surviving contract is the flag under a terminal-ish status.)
        chat_id = self.make_chat()
        feature = self.make_feature(title="Alpha", status="complete")
        self.flush_seed_events()
        sub_id = self.subscribe(chat_id, "feature", feature["id"],
                                "attention")
        self.park_watch_call(chat_id, sub_id, "feature", feature["id"],
                             "attention")
        # The flag satisfies the 'attention' condition while the
        # status stays terminal-ish ('complete').
        self.store.update_feature(feature["id"], needs_attention=1)
        self.assertEqual(self.dispatcher.evaluate_feature(feature["id"]), 1)
        result = self.last_result(chat_id)
        self.assertIn("Status: complete", result)
        self.assertIn("Needs attention: yes", result)
        self.assertNotIn("Trigger:", result)
        self.assertTrue(self.wait_for(lambda: self.resume_calls))
        self.assertTrue(self.wait_for_turn_end(chat_id))

    def test_feature_result_history_is_bounded(self):
        # Scenario 2: only the last HISTORY_ROWS history rows render.
        chat_id = self.make_chat()
        feature = self.make_feature(title="Alpha", status="running")
        self.flush_seed_events()
        self.park_subscription(chat_id, feature["id"])
        for _ in range(8):
            self.store.update_feature(feature["id"], status="running")
            self.store.update_feature(feature["id"], status="complete")
        events_log.publish_transition(events_log.FEATURE_TRANSITION_TOPIC,
                                      {"featureId": feature["id"]})
        self.assertEqual(self.consume(), 1)
        rows = [line for line in self.last_result(chat_id).splitlines()
                if line.startswith("- ")]
        self.assertGreater(len(rows), 0)
        self.assertLessEqual(len(rows), _common.HISTORY_ROWS)
        self.assertTrue(self.wait_for(lambda: self.resume_calls))
        self.assertTrue(self.wait_for_turn_end(chat_id))

    def test_feature_result_without_history_renders_no_section(self):
        # Scenario 3: the no-history case — the history section is
        # simply absent (the delivered path renders no placeholder).
        # Fired through the direct evaluation seam: the subscription
        # condition ('complete') is already satisfied by the record.
        chat_id = self.make_chat()
        # The creation history row is removed so the record truly has
        # no history (the delivered path renders no placeholder).
        feature = self.make_feature(status="complete")
        self.flush_seed_events()
        with self.store._board() as conn:  # noqa: SLF001
            conn.execute("DELETE FROM card_history WHERE card_id = ?",
                         (feature["id"],))
        self.park_subscription(chat_id, feature["id"])
        self.assertEqual(self.dispatcher.evaluate_feature(feature["id"]), 1)
        result = self.last_result(chat_id)
        self.assertIn("Watch fired: feature %s" % feature["id"], result)
        self.assertNotIn("Recent history", result)
        self.assertTrue(self.wait_for(lambda: self.resume_calls))
        self.assertTrue(self.wait_for_turn_end(chat_id))

    def test_feature_result_degrades_when_history_read_fails(self):
        # Scenario 4: a broken history read degrades the section away —
        # the result still carries the record and is never an error.
        chat_id = self.make_chat()
        feature = self.make_feature(title="Alpha", status="running")
        self.flush_seed_events()
        self.park_subscription(chat_id, feature["id"])
        self.store.update_feature(feature["id"], status="complete")
        with mock.patch.object(
                self.dispatcher, "store",
                new=_HistoryBrokenStore(self.store)):
            self.assertEqual(self.dispatcher.evaluate_feature(feature["id"]), 1)
        result = self.last_result(chat_id)
        self.assertIn("Watch fired: feature %s" % feature["id"], result)
        self.assertIn("Status: complete", result)
        self.assertNotIn("Recent history", result)
        self.assertFalse(result.startswith("error:"))
        self.assertTrue(self.wait_for(lambda: self.resume_calls))
        self.assertTrue(self.wait_for_turn_end(chat_id))

    def test_vanished_feature_expires_instead_of_firing(self):
        # The delivered-path equivalent of the retired formatter's
        # vanished-feature degradation: the dispatcher re-reads the
        # authoritative status before firing, so a deleted feature
        # expires the pending subscription — no result is ever
        # delivered for it, and no error escapes.
        chat_id = self.make_chat()
        feature = self.make_feature()
        self.flush_seed_events()
        sub_id = self.park_subscription(chat_id, feature["id"])
        self.store.delete_feature(feature["id"])
        # The pending subscription expires on the next evaluation
        # pass (lazy expiry: the feature is gone, nothing fires).
        self.assertEqual(
            self.dispatcher.evaluate_feature(feature["id"]), 0)
        self.assertEqual(self.subscription(sub_id)["status"], "expired")
        # No notification tool result was ever appended to the chat
        # (only the parked watch call is stored).
        roles = [m["role"] for m in self.chat_store.list_messages(chat_id)]
        self.assertNotIn("tool", roles)


class _HistoryBrokenStore:
    """A store proxy whose ``feature_history`` raises (decoration seam)."""

    def __init__(self, real):
        self._real = real

    def __getattr__(self, name):
        return getattr(self._real, name)

    def feature_history(self, feature_id):
        raise RuntimeError("history read broken")


if __name__ == "__main__":
    unittest.main()
