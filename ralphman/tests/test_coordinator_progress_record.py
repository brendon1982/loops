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

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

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
        # global index. The write is round-scoped: the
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

        # Round-scoped rows: the store holds one row per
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
        # the concatenated view).
        review_rounds = [c["progress_round"] for c in runner.calls[:2]]
        self.assertEqual(review_rounds, [1, 1])
        self.assertIsNone(runner.calls[2]["progress_round"])


class CondensationTest(CoordinatorTestBase):
    """Coordinator-enforced condensation (mechanical).

    When the concatenated progress record exceeds
    ``CONDENSE_THRESHOLD`` characters, the coordinator condenses it
    before consolidation runs: older rounds are replaced by a short
    ``## History`` summary (their full rows deleted), the latest
    round survives verbatim, and consolidation's view (the
    concatenated read) includes the condensed history.
    """

    def setUp(self):
        super().setUp()
        import paths
        self._orig_data_dir = paths.DATA_DIR
        paths.DATA_DIR = os.path.join(self.tmpdir, "data")
        # Three rounds: the default cap (2) would stop round 3 with a
        # ``cap`` outcome before consolidation ever ran.
        self.settings["maxPipelineRounds"] = 3

    def tearDown(self):
        import paths
        paths.DATA_DIR = self._orig_data_dir
        super().tearDown()

    def _record_path(self, feature_id):
        import paths
        return os.path.join(paths.DATA_DIR, "review-progress",
                            "%s.db" % feature_id)

    def _run_round(self, runner, sentinel, round_number):
        """One pipeline round whose review step writes ``sentinel``
        into the round's row (round-scoped, like the runner wiring)."""
        seen = []

        def responder(index, call):
            seen.append(index)
            if len(seen) == 1:  # the first review step of this round
                call["progress_store"].append(
                    "Round %d finding: %s" % (round_number, sentinel),
                    round=call["progress_round"])
            return None

        runner.responder = responder
        self.store.update_feature(self.feature["id"], status="reviewing")
        self.coordinator.run_pipeline(self.feature["id"])

    def test_oversized_record_is_condensed_latest_round_verbatim(self):
        from ralphman.coordinator.pipeline import CONDENSE_THRESHOLD
        from ralphman.loop.progress_store import ProgressStore

        feature = self.make_feature()
        self.feature = feature
        runner = FakeAgentRunner()
        self.coordinator._agent_runner = runner
        self.start_coordinator()

        # Rounds 1 and 2 stay under the threshold; round 3's step
        # writes a chunk that pushes the concatenated record over it.
        self._run_round(runner, "SMALL-1", 1)
        self._run_round(runner, "SMALL-2", 2)
        self._run_round(runner, "X" * (CONDENSE_THRESHOLD + 500), 3)

        store = ProgressStore(self._record_path(feature["id"]))
        record = store.read()

        # The latest round survives verbatim.
        self.assertIn("## Round 3", record)
        self.assertIn("X" * (CONDENSE_THRESHOLD + 500), record)
        # Older rounds' full text is gone; the ``## History`` summary
        # names them and consolidation's view includes it.
        self.assertNotIn("SMALL-1", record)
        self.assertNotIn("SMALL-2", record)
        self.assertIn("## History", record)
        self.assertIn("1, 2", record)
        self.assertLess(record.index("## History"),
                        record.index("## Round 3"))
        # The stored record is bounded: history + latest round only.
        self.assertLess(len(record), CONDENSE_THRESHOLD + 2000)
        # The deleted rows are gone, not just empty.
        self.assertEqual([r for r, _ in store.list_rounds()], [1, 3])

        # Consolidation's view is the concatenated read (``round=None``
        # — the consolidation call carries no round): it saw the
        # condensed history plus the latest round verbatim. The store
        # object is per-round (the coordinator opens a fresh one per
        # run over the same path), so identity is not the contract —
        # the path is.
        consolidation_call = runner.calls[-1]
        self.assertIsNone(consolidation_call["progress_round"])
        self.assertEqual(consolidation_call["progress_store"].db_path,
                         runner.calls[0]["progress_store"].db_path)

    def test_record_under_threshold_is_not_condensed(self):
        """The boundary: a record at or under the threshold is left
        alone — every round survives verbatim."""
        from ralphman.coordinator.pipeline import CONDENSE_THRESHOLD
        from ralphman.loop.progress_store import ProgressStore

        feature = self.make_feature()
        self.feature = feature
        runner = FakeAgentRunner()
        self.coordinator._agent_runner = runner
        self.start_coordinator()

        # The concatenated record lands just under the threshold:
        # the round headers and blank-line joins add ~100 characters
        # on top of the stored text, so the chunks leave ~200 of head-
        # room (the boundary is the concatenated length itself).
        self._run_round(runner, "KEEP-1", 1)
        self._run_round(runner, "KEEP-2", 2)
        self._run_round(runner, "Y" * (CONDENSE_THRESHOLD - 200), 3)

        store = ProgressStore(self._record_path(feature["id"]))
        record = store.read()
        self.assertIn("KEEP-1", record)
        self.assertIn("KEEP-2", record)
        self.assertIn("Y" * (CONDENSE_THRESHOLD - 200), record)
        self.assertNotIn("## History", record)
        self.assertEqual([r for r, _ in store.list_rounds()], [1, 2, 3])


if __name__ == "__main__":
    unittest.main()
