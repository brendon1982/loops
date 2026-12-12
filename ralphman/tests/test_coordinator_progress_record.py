#!/usr/bin/env python3
"""Per-feature progress-record lifecycle tests for the coordinator.

Split out of ``test_coordinator_rollup.py`` (goal: per-feature
reviewer progress record; the rollup module hit the 500-line file-size
limit). Shared fixtures live in ``coordinator_helpers.py``.

Run with:  python -m unittest ralphman.tests.test_coordinator_progress_record -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from coordinator_helpers import (  # noqa: E402
    CoordinatorTestBase,
    FakeAgentRunner,
)


class ProgressRecordLifecycleTest(CoordinatorTestBase):
    """The per-feature progress record persists across pipeline rounds.

    The coordinator opens ``<data_dir>/review-progress/<feature_id>.db``
    per round and appends a ``## Round N`` header section; the record
    is deliberately durable across rounds (append + the store's
    head+tail prompt truncation manage growth), so round 2's record
    still contains round 1's text.
    """

    def setUp(self):
        super().setUp()
        # The coordinator's ``_open_progress_store`` resolves the data
        # dir through ``paths.DATA_DIR``; point it at this test's temp
        # dir so the record DBs never touch the real data directory.
        import paths
        self._orig_data_dir = paths.DATA_DIR
        paths.DATA_DIR = os.path.join(self.tmpdir, "data")

    def tearDown(self):
        import paths
        paths.DATA_DIR = self._orig_data_dir
        super().tearDown()

    def test_record_persists_across_two_rounds(self):
        feature = self.make_feature()
        runner = FakeAgentRunner()
        self.coordinator._agent_runner = runner
        self.start_coordinator()

        # Round 1: the lint step writes into the record; the round
        # header (``## Round 1``) is already there (the coordinator
        # appends it before the steps run).
        def round1_responder(index, call):
            if index == 0:  # the lint review step
                call["progress_store"].append(
                    "Round 1 finding: SENTINEL-ROUND-1")
            return None

        runner.responder = round1_responder
        self.store.update_feature(feature["id"], status="reviewing")
        self.coordinator.run_pipeline(feature["id"])
        self.assertEqual(
            self.store.get_feature(feature["id"])["status"], "complete")

        import paths
        record_path = os.path.join(
            paths.DATA_DIR, "review-progress", "%s.db" % feature["id"])
        self.assertTrue(os.path.exists(record_path))

        # Round 2: the record still holds round 1's text plus round 2's
        # own row. NOTE: the fake runner's call index accumulates
        # across rounds (round 2's calls are indices 3+), so the
        # responder counts its own calls instead of checking the
        # global index. The write is round-scoped (goal 16): the
        # coordinator passes the current round as ``progress_round``,
        # and the responder writes through the round-scoped API the
        # same way the runner's ``progress_update`` wiring does.
        round2_calls = []

        def round2_responder(index, call):
            round2_calls.append(index)
            if len(round2_calls) == 1:  # the lint review step
                call["progress_store"].append(
                    "Round 2 finding: SENTINEL-ROUND-2",
                    round=call["progress_round"])
            return None

        runner.responder = round2_responder
        self.store.update_feature(feature["id"], status="reviewing")
        self.coordinator.run_pipeline(feature["id"])

        from ralphman.loop.progress_store import ProgressStore
        store = ProgressStore(record_path)

        # The concatenated view (``round=None``) still shows both
        # rounds in order, each under its header — the compatibility
        # contract with the pre-round-dimension blob.
        record = store.read()
        self.assertIn("## Round 1", record)
        self.assertIn("SENTINEL-ROUND-1", record)
        self.assertIn("## Round 2", record)
        self.assertIn("SENTINEL-ROUND-2", record)
        # Round 1's section comes before round 2's (append semantics).
        self.assertLess(record.index("## Round 1"),
                        record.index("## Round 2"))

        # Round-scoped rows (goal 16): the store holds one row per
        # round; round 2's writes did not touch round 1's row.
        round1_row = store.read(round=1)
        self.assertIn("SENTINEL-ROUND-1", round1_row)
        self.assertNotIn("SENTINEL-ROUND-2", round1_row)
        round2_row = store.read(round=2)
        self.assertIn("SENTINEL-ROUND-2", round2_row)
        self.assertNotIn("SENTINEL-ROUND-1", round2_row)

        # Every agent call received a store, and both rounds' stores
        # point at the same record file (one record per feature, not
        # per round — the coordinator opens a fresh store object per
        # round over the same path).
        self.assertTrue(all(c["progress_store"] is not None
                            for c in runner.calls))
        paths_seen = {c["progress_store"].db_path for c in runner.calls}
        self.assertEqual(paths_seen, {record_path})

        # The review steps' wiring is round-scoped: each step call
        # carries its round (the consolidation call — no round — keeps
        # the concatenated view, goal 17).
        review_rounds = [c["progress_round"] for c in runner.calls[:2]]
        self.assertEqual(review_rounds, [1, 1])
        self.assertIsNone(runner.calls[2]["progress_round"])


if __name__ == "__main__":
    unittest.main()
