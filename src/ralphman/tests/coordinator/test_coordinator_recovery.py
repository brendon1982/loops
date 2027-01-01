#!/usr/bin/env python3
"""Recovery and lifecycle tests for the feature coordinator
(ralphman/coordinator/): stranded-``reviewing`` / stranded-``attention``
remapping at startup, the housekeeping-thread gate, and
lagging-cursor hygiene.

Split out of the former ``test_coordinator.py`` (goal: split by area).
Shared fixtures live in ``coordinator_helpers.py``.

Run with:  python -m unittest ralphman.tests.coordinator.test_coordinator_recovery -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from coordinator_helpers import (  # noqa: E402
    CoordinatorTestBase,
    events_log,
)


class RecoveryTest(CoordinatorTestBase):
    def test_reviewing_feature_with_done_cards_is_remapped_complete(self):
        feature = self.make_feature(status="reviewing")
        self.make_card(feature["id"], column="done")
        recovered = self.coordinator.recover()
        self.assertEqual(recovered, [{"featureId": feature["id"],
                                      "status": "complete"}])
        self.assertEqual(self.store.get_feature(feature["id"])["status"],
                         "complete")

    def test_reviewing_feature_with_open_cards_is_remapped_running(self):
        feature = self.make_feature(status="reviewing")
        self.make_card(feature["id"], column="done")
        self.make_card(feature["id"], column="wip")
        recovered = self.coordinator.recover()
        self.assertEqual(recovered, [{"featureId": feature["id"],
                                      "status": "running"}])
        self.assertEqual(self.store.get_feature(feature["id"])["status"],
                         "running")

    def test_reviewing_feature_without_cards_is_remapped_running(self):
        # An empty feature cannot be complete (no cards are done),
        # so it goes back to running.
        feature = self.make_feature(status="reviewing")
        recovered = self.coordinator.recover()
        self.assertEqual(recovered, [{"featureId": feature["id"],
                                      "status": "running"}])

    def test_attention_feature_is_remapped_running(self):
        # ``attention`` is retired (flag-only now): a stranded row is
        # remapped unconditionally to ``running`` — no rollup check,
        # even when every card is done.
        feature = self.make_feature(status="attention")
        self.make_card(feature["id"], column="done")
        recovered = self.coordinator.recover()
        self.assertEqual(recovered, [{"featureId": feature["id"],
                                      "status": "running"}])
        self.assertEqual(self.store.get_feature(feature["id"])["status"],
                         "running")

    def test_recovery_ignores_other_statuses(self):
        self.make_feature(title="running", status="running")
        self.make_feature(title="complete", status="complete")
        self.assertEqual(self.coordinator.recover(), [])

    def test_recovery_resets_lagging_consumer_cursors(self):
        # Cursor hygiene: a cursor behind the pruned window is
        # reset per the documented rule during recovery, so a restart
        # never strands a consumer.
        self.log.publish("board", "card_created", {"cardId": "c1"})
        self.log.publish("board", "card_updated", {"cardId": "c1"})
        self.log.ack("lagging-consumer", 1)
        # Prune with a row-count cap: rows 1-2 fall out of the window
        # and the cursor now points at deleted rows.
        capped = events_log.EventLog(self.board_path, max_rows=1)
        self.assertEqual(capped.prune(), 1)
        self.coordinator.recover()
        # The stored cursor was reset to the oldest surviving row minus
        # one (the documented rule): the consumer re-reads from the
        # oldest surviving row.
        self.assertEqual(self.log.get_cursor("lagging-consumer"), 1)
        rows = self.log.read_events("lagging-consumer")
        self.assertEqual([r["seq"] for r in rows], [2])


class StoppedCoordinatorTest(CoordinatorTestBase):
    def test_started_coordinator_resumes(self):
        # The housekeeping thread starts and stops cleanly; recovery
        # (which runs before the start) remaps stranded features.
        feature = self.make_feature(status="reviewing")
        self.make_card(feature["id"], column="done")
        self.coordinator.recover()
        self.assertEqual(self.store.get_feature(feature["id"])["status"],
                         "complete")
        self.start_coordinator()
        self.assertTrue(self.coordinator.is_running)
        self.coordinator.stop()
        self.assertFalse(self.wait_for(lambda: self.coordinator.is_running))


if __name__ == "__main__":
    unittest.main()
