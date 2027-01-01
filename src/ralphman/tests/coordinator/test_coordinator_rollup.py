#!/usr/bin/env python3
"""Rollup tests for the feature coordinator
(ralphman/coordinator/): the running-to-complete rollup, the
attention-flag lifecycle on goal failures, and the attention
clearing rules.

Split out of the former ``test_coordinator.py`` (goal: split by area).
Shared fixtures live in ``coordinator_helpers.py``.

Run with:  python -m unittest ralphman.tests.coordinator.test_coordinator_rollup -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import ralphman.events_log  # noqa: E402
events_log = ralphman.events_log  # noqa: F811
from coordinator_helpers import (  # noqa: E402
    CoordinatorTestBase,
)


class RollupTest(CoordinatorTestBase):
    def test_rollup_completes_feature_when_all_cards_done(self):
        feature = self.make_feature()
        card = self.make_card(feature["id"], column="wip")
        self.start_coordinator()
        self.coordinator.on_card_done(
            self.store.get_card(card["id"]))  # still in wip: no rollup
        self.assertEqual(self.store.get_feature(feature["id"])["status"],
                         "running")
        self.coordinator.on_card_done(
            self.store.move_card(card["id"], "done", reason="scheduler"))
        # The rollup hook is synchronous: the feature is complete.
        self.assertEqual(self.store.get_feature(feature["id"])["status"],
                         "complete")
        # The status transitions are recorded in the feature history.
        history = self.store.feature_history(feature["id"])
        transitions = [(row["from_column"], row["to_column"])
                       for row in history if row["reason"] == "status"]
        self.assertIn(("running", "complete"), transitions)

    def test_rollup_waits_for_every_card_done(self):
        feature = self.make_feature()
        first = self.make_card(feature["id"], column="wip")
        second = self.make_card(feature["id"], column="wip")
        self.start_coordinator()
        self.coordinator.on_card_done(
            self.store.move_card(first["id"], "done", reason="scheduler"))
        # One card is still in wip: the feature stays running.
        self.assertEqual(self.store.get_feature(feature["id"])["status"],
                         "running")
        self.coordinator.on_card_done(
            self.store.move_card(second["id"], "done", reason="scheduler"))
        self.assertEqual(self.store.get_feature(feature["id"])["status"],
                         "complete")

    def test_rollup_ignores_non_running_features(self):
        # A draft feature is not completed by the rollup hook even
        # when every card is done (only ``running`` features roll up).
        feature = self.make_feature(status="draft")
        card = self.make_card(feature["id"], column="wip")
        self.start_coordinator()
        self.coordinator.on_card_done(
            self.store.move_card(card["id"], "done", reason="scheduler"))
        self.assertEqual(self.store.get_feature(feature["id"])["status"],
                         "draft")

    def test_rollup_inert_for_archived_feature(self):
        # An archived feature never rolls up: archiving is terminal
        # for the pipeline, so every card done under it leaves the
        # status 'archived' (not 'complete').
        # Archive while the card sits in todo (the in-flight refusal
        # only guards ``wip``), then complete the card underneath the
        # archived feature and fire the rollup hook.
        feature = self.make_feature()
        card = self.make_card(feature["id"], column="todo")
        self.store.archive_feature(feature["id"])
        self.start_coordinator()
        self.coordinator.on_card_done(
            self.store.move_card(card["id"], "done", reason="scheduler"))
        self.assertEqual(self.store.get_feature(feature["id"])["status"],
                         "archived")
        # No status transition row was appended by the hook.
        statuses = [row["to_column"]
                    for row in self.store.feature_history(feature["id"])
                    if row["reason"] == "status"]
        self.assertEqual(statuses, ["archived"])


class HookLoggingTest(CoordinatorTestBase):
    """Scheduler-hook store failures are logged, not swallowed."""

    def test_on_card_done_missing_feature_logs_warning(self):
        # A card whose feature is gone must not crash the hook, but the
        # failure is logged with the feature id.
        # create_card validates the feature id, so the card is created
        # against a real feature that is then deleted underneath the
        # hook — the store lookup fails exactly like a vanished feature.
        feature = self.make_feature()
        card = self.make_card(feature["id"], column="done")
        with self.store._board() as conn:
            conn.execute("DELETE FROM features WHERE id = ?",
                         (feature["id"],))
        with self.assertLogs("ralphman.coordinator", level="WARNING") as logs:
            self.coordinator.on_card_done(card)
        self.assertTrue(any(feature["id"] in line
                            for line in logs.output))

    def test_on_card_failed_missing_feature_logs_warning(self):
        # create_card validates the feature id, so the card is created
        # against a real feature that is then deleted underneath the
        # hook — the store lookup fails exactly like a vanished feature.
        feature = self.make_feature()
        card = self.make_card(feature["id"], column="failed")
        with self.store._board() as conn:
            conn.execute("DELETE FROM features WHERE id = ?",
                         (feature["id"],))
        with self.assertLogs("ralphman.coordinator", level="WARNING") as logs:
            self.coordinator.on_card_failed(card)
        self.assertTrue(any(feature["id"] in line
                            for line in logs.output))


class TransitionPublishTest(CoordinatorTestBase):
    """Coordinator transitions publish on the permanent board stream.

    The publishes come from the production transition path itself (no
    hand-publish in the test): the rollup, ``start_feature``, and the
    attention note all go through the coordinator's publish helpers.
    """

    def _board_events(self):
        return self.log.read_events("rollup-publish-test", after_seq=0,
                                    channel=events_log.BOARD_CHANNEL)

    def _topic_rows(self, topic):
        return self.log.read_events("rollup-publish-test", after_seq=0,
                                    channel=topic)

    def _feature_events(self):
        """Board rows that carry a full feature record (the store's
        creation events are excluded)."""
        return [row for row in self._board_events()
                if row["payload"].get("type") in ("feature_moved",
                                                  "feature_updated")]

    def test_rollup_publishes_feature_moved_and_transition(self):
        feature = self.make_feature()
        card = self.make_card(feature["id"], column="wip")
        self.start_coordinator()
        self.coordinator.on_card_done(
            self.store.move_card(card["id"], "done", reason="scheduler"))
        # The board channel carries the completed feature record
        # (the store's own ``feature_created`` creation row is excluded).
        rows = self._feature_events()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["type"], "feature_moved")
        payload = rows[0]["payload"]
        self.assertEqual(payload["type"], "feature_moved")
        self.assertEqual(payload["feature"]["id"], feature["id"])
        self.assertEqual(payload["feature"]["status"], "complete")
        # The internal topic carries the transition hook payload.
        topic_rows = self._topic_rows(events_log.FEATURE_TRANSITION_TOPIC)
        self.assertEqual(len(topic_rows), 1)
        self.assertEqual(topic_rows[0]["type"],
                         events_log.FEATURE_TRANSITION_TOPIC)
        self.assertEqual(topic_rows[0]["payload"]["featureId"],
                         feature["id"])

    def test_start_feature_publishes_draft_to_running(self):
        feature = self.make_feature(status="draft")
        self.start_coordinator()
        started = self.coordinator.start_feature(feature["id"])
        self.assertEqual(started["status"], "running")
        rows = self._feature_events()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["type"], "feature_moved")
        self.assertEqual(rows[0]["payload"]["feature"]["status"],
                         "running")
        topic_rows = self._topic_rows(events_log.FEATURE_TRANSITION_TOPIC)
        self.assertEqual(len(topic_rows), 1)
        self.assertEqual(topic_rows[0]["payload"]["featureId"],
                         feature["id"])

    def test_start_feature_noop_publishes_nothing(self):
        # Already running: no transition, no events.
        feature = self.make_feature(status="running")
        self.start_coordinator()
        self.coordinator.start_feature(feature["id"])
        self.assertEqual(self._feature_events(), [])
        self.assertEqual(
            self._topic_rows(events_log.FEATURE_TRANSITION_TOPIC), [])

    def test_attention_note_publishes_feature_updated(self):
        # The attention note is a text-only edit: the API-layer
        # convention is ``feature_updated`` (not ``feature_moved``),
        # plus the transition topic for the watch machinery.
        feature = self.make_feature()
        self.coordinator._note_attention(feature["id"], "boom")
        rows = self._feature_events()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["type"], "feature_updated")
        self.assertIn("[attention] boom",
                      rows[0]["payload"]["feature"]["description"])
        topic_rows = self._topic_rows(events_log.FEATURE_TRANSITION_TOPIC)
        self.assertEqual(len(topic_rows), 1)
        self.assertEqual(topic_rows[0]["payload"]["featureId"],
                         feature["id"])


class FailureFlagTest(CoordinatorTestBase):
    def test_goal_failure_flags_attention_and_flag_clears(self):
        feature = self.make_feature()
        card = self.make_card(feature["id"], column="wip")
        self.start_coordinator()
        # The failure lifecycle is atomic: the halt flag is set in the
        # same transaction as the move to ``failed`` (the scheduler's
        # failure path), so no observer can see "failed but flag unset".
        self.store.move_card(
            card["id"], "failed", reason="scheduler",
            flag_feature_attention=feature["id"])
        self.assertEqual(
            self.store.get_feature(feature["id"])["needs_attention"], 1)
        # The user resolves the failed card (moves it back to todo).
        self.store.move_card(card["id"], "todo", reason="user")
        self.assertTrue(self.wait_for(
            lambda: self.store.get_feature(feature["id"])["needs_attention"]
            == 0))

    def test_refresh_attention_clear_writes_one_history_row(self):
        # The coordinator's clear path (refresh_attention) goes through
        # the store's atomic flag write: exactly one ``attention_cleared``
        # history row appears alongside the flag change.
        feature = self.make_feature()
        card = self.make_card(feature["id"], column="wip")
        self.store.move_card(
            card["id"], "failed", reason="scheduler",
            flag_feature_attention=feature["id"])
        self.store.move_card(card["id"], "todo", reason="user")
        self.coordinator.refresh_attention()
        self.assertEqual(
            self.store.get_feature(feature["id"])["needs_attention"], 0)
        cleared = [r for r in self.store.card_history(feature["id"])
                   if r["reason"] == "attention_cleared"]
        self.assertEqual(len(cleared), 1)
        # Running the clear again is a no-op: no additional row.
        self.coordinator.refresh_attention()
        cleared = [r for r in self.store.card_history(feature["id"])
                   if r["reason"] == "attention_cleared"]
        self.assertEqual(len(cleared), 1)

    def test_attention_flag_clears_regardless_of_other_status(self):
        # The retired ``attention`` status used to keep the flag set;
        # now that attention is flag-only, any non-draft status keeps
        # the flag on its automatic clear path like every other
        # status (the flag clears once no failed cards remain).
        feature = self.make_feature()
        self.store.update_feature(feature["id"], needs_attention=1)
        self.start_coordinator()
        self.assertTrue(self.wait_for(
            lambda: not self.store.get_feature(feature["id"])[
                "needs_attention"], timeout=2.0))


if __name__ == "__main__":
    unittest.main()
