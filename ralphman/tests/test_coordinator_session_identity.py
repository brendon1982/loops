#!/usr/bin/env python3
"""Coordinator identity test: the feature/run composite reaches the agent.

The browser tools' session contract is host-agnostic; the review
pipeline's job is to derive the composite identity
(``feature:<id>:run:<n>``) so concurrent review steps against the
same feature never collide on one lease. The agent runner is faked
(:class:`FakeAgentRunner` records every keyword argument), so the
assertion is on forwarding, not on any real agent run.

Run with:  python -m unittest ralphman.tests.test_coordinator_session_identity -v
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


class SessionIdentityTest(CoordinatorTestBase):
    """Every agent invocation carries the composite session identity."""

    def setUp(self):
        super().setUp()
        # ``_open_progress_store`` resolves through ``paths.DATA_DIR``;
        # sandbox it so the record DBs never touch the real data dir.
        import paths
        self._orig_data_dir = paths.DATA_DIR
        paths.DATA_DIR = os.path.join(self.tmpdir, "data")

    def tearDown(self):
        import paths
        paths.DATA_DIR = self._orig_data_dir
        super().tearDown()

    def _run_one_round(self):
        feature = self.make_feature()
        runner = FakeAgentRunner()
        self.coordinator._agent_runner = runner
        self.start_coordinator()
        self.store.update_feature(feature["id"], status="reviewing")
        self.coordinator.run_pipeline(feature["id"])
        return feature, runner

    def test_review_steps_and_consolidation_get_composite_identity(self):
        feature, runner = self._run_one_round()
        # One or more configured review steps + one consolidation run;
        # the exact step count comes from settings, so assert the
        # forwarding property, not the pipeline shape.
        self.assertGreaterEqual(len(runner.calls), 2)
        run = self.store.list_pipeline_runs(feature["id"])[-1]
        expected = "feature:%s:run:%s" % (feature["id"], run["id"])
        for call in runner.calls:
            self.assertEqual(call["session_id"], expected)

    def test_two_rounds_get_distinct_identities(self):
        feature, runner = self._run_one_round()
        # Round 2: propose a goal so the feature returns to reviewing.
        def propose(index, call):
            if index == 2:  # the consolidation agent
                call["proposal_context"]  # bound; the fake does not run
                # Materialize via the store directly (the real
                # propose_goal tool path needs a wired board store).
                self.store.create_proposal(
                    feature_id=feature["id"], title="follow-up",
                    body="b", rationale="r", run_id=run["id"])
            return None

        runner.responder = propose
        run_id = self.store.list_pipeline_runs(feature["id"])[-1]["id"]
        self.store.update_feature(feature["id"], status="reviewing")
        self.coordinator.run_pipeline(feature["id"])
        sessions = [call["session_id"] for call in runner.calls]
        round1_session = "feature:%s:run:%s" % (feature["id"], run_id)
        self.assertIn(round1_session, sessions)
        round2_run = self.store.list_pipeline_runs(feature["id"])[-1]
        self.assertEqual(round2_run["round"], 2)
        round2_session = "feature:%s:run:%s" % (
            feature["id"], round2_run["id"])
        # The round-2 calls carry the new composite, not the old one:
        # everything after the last round-1 invocation is round 2.
        boundary = sessions.index(round2_session)
        # sanity: no round-1 identity leaks into the round-2 calls
        self.assertNotIn(round1_session, sessions[boundary:])
        self.assertIn(round2_session, sessions[boundary:])


if __name__ == "__main__":
    unittest.main()
