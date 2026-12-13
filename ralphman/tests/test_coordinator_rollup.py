#!/usr/bin/env python3
"""Rollup and pipeline-run tests for the feature coordinator
(ralphman/coordinator.py): the reviewing rollup, findings
materialization, consolidation context, step failure/stopped handling,
round cap, goal-failure attention flags, and per-step token totals.

Split out of the former ``test_coordinator.py`` (goal: split by area).
Shared fixtures live in ``coordinator_helpers.py``.

Run with:  python -m unittest ralphman.tests.test_coordinator_rollup -v
"""

import os
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from coordinator_helpers import (  # noqa: E402
    CoordinatorTestBase,
    FakeAgentRunner,
    FakeResult,
    GOAL_TEXT_TEMPLATE,
)


class RollupTest(CoordinatorTestBase):
    def test_rollup_triggers_pipeline_and_clean_round_completes(self):
        feature = self.make_feature()
        card = self.make_card(feature["id"], column="wip")
        self.start_handoff()
        self.coordinator.on_card_done(
            self.store.get_card(card["id"]))  # still in wip: no rollup
        self.assertEqual(self.store.get_feature(feature["id"])["status"],
                         "running")
        self.coordinator.on_card_done(
            self.store.move_card(card["id"], "done", reason="scheduler"))
        # The feature moved to reviewing; the pipeline ran on the
        # consumer thread and the clean round completed it.
        self.assertTrue(self.wait_for(
            lambda: self.store.get_feature(feature["id"])["status"]
            == "complete"))
        runs = self.store.list_pipeline_runs(feature["id"])
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]["round"], 1)
        self.assertEqual(runs[0]["status"], "complete")
        self.assertEqual(runs[0]["outcome"], "clean")
        # Both review steps plus the consolidation ran, in order.
        steps = self.store.list_pipeline_steps(runs[0]["id"])
        self.assertEqual([s["name"] for s in steps],
                         ["lint", "docs", "consolidation"])
        self.assertTrue(all(s["status"] == "complete" for s in steps))
        # The status transitions are recorded in the feature history.
        history = self.store.feature_history(feature["id"])
        transitions = [(row["from_column"], row["to_column"])
                       for row in history if row["reason"] == "status"]
        self.assertIn(("running", "reviewing"), transitions)
        self.assertIn(("reviewing", "complete"), transitions)

    def test_findings_materialize_goals_and_return_feature_to_running(self):
        feature = self.make_feature()
        card = self.make_card(feature["id"], column="wip")

        def responder(index, call):
            if call["proposal_context"] is not None:
                # The consolidation agent proposes two follow-up goals.
                self.store.record_proposal(
                    feature["id"], call["proposal_context"][1],
                    title="Fix the lint", body="Repair the lint errors.",
                    rationale="The review found lint failures.")
                self.store.record_proposal(
                    feature["id"], call["proposal_context"][1],
                    title="Update the docs", body="Refresh the docs.",
                    rationale="The review found stale docs.")
            return None

        self.coordinator._agent_runner = FakeAgentRunner(responder)
        self.start_handoff()
        self.coordinator.on_card_done(
            self.store.move_card(card["id"], "done", reason="scheduler"))
        # The consumer thread ran the round; the findings materialized
        # and the feature is back to running.
        self.assertTrue(self.wait_for(
            lambda: self.store.get_feature(feature["id"])["status"]
            == "running"
            and len(self.store.list_pipeline_runs(feature["id"])) == 1))
        runs = self.store.list_pipeline_runs(feature["id"])
        self.assertEqual(runs[0]["outcome"], "findings")
        # The proposals are materialized as todo cards scoped to the
        # feature, with the goal text from title/body/rationale.
        proposals = self.store.list_proposals(feature_id=feature["id"])
        self.assertEqual(len(proposals), 2)
        self.assertTrue(all(p["status"] == "materialized"
                            for p in proposals))
        cards = self.store.cards_for_feature(feature["id"])
        new_cards = [c for c in cards if c["id"] != card["id"]]
        self.assertEqual(len(new_cards), 2)
        for proposal, new_card in zip(proposals, new_cards):
            self.assertEqual(new_card["column"], "todo")
            self.assertEqual(new_card["title"], proposal["title"])
            self.assertEqual(new_card["description"],
                             GOAL_TEXT_TEMPLATE.format(
                                 title=proposal["title"],
                                 body=proposal["body"],
                                 rationale=proposal["rationale"]))
            self.assertEqual(proposal["materialized_card_id"],
                             new_card["id"])

    def test_consolidation_binds_feature_and_run_context(self):
        feature = self.make_feature()
        card = self.make_card(feature["id"], column="wip")
        self.start_handoff()
        self.coordinator.on_card_done(
            self.store.move_card(card["id"], "done", reason="scheduler"))
        self.assertTrue(self.wait_for(
            lambda: len(self.coordinator._agent_runner.calls) == 3))
        calls = self.coordinator._agent_runner.calls
        self.assertEqual(len(calls), 3)  # lint, docs, consolidation
        # Only the consolidation run carries the proposal context.
        self.assertIsNone(calls[0]["proposal_context"])
        self.assertIsNone(calls[1]["proposal_context"])
        context = calls[2]["proposal_context"]
        self.assertIsNotNone(context)
        feature_id, run_id = context
        self.assertEqual(feature_id, feature["id"])
        self.assertEqual(run_id,
                         self.store.list_pipeline_runs(feature["id"])[0]["id"])
        # The consolidation registry is the review registry + propose_goal.
        from tools import consolidation_registry
        self.assertIs(calls[2]["registry"], consolidation_registry)
        names = [spec["function"]["name"]
                 for spec in consolidation_registry.TOOLS]
        self.assertIn("propose_goal", names)

    def test_step_failure_fails_the_run(self):
        feature = self.make_feature()
        card = self.make_card(feature["id"], column="wip")

        def responder(index, call):
            if call["instructions"] == "Check the docs.":
                return FakeResult("failed", "docs step exploded")
            return None

        self.coordinator._agent_runner = FakeAgentRunner(responder)
        self.start_handoff()
        self.coordinator.on_card_done(
            self.store.move_card(card["id"], "done", reason="scheduler"))
        self.assertTrue(self.wait_for(
            lambda: "[attention]" in
            (self.store.get_feature(feature["id"])["description"] or "")))
        runs = self.store.list_pipeline_runs(feature["id"])
        self.assertEqual(runs[0]["status"], "failed")
        self.assertIn("docs", runs[0]["outcome"])
        # The failed run sends the feature to attention with
        # the flag set and an explanatory note — never complete, never
        # left sitting in reviewing.
        feature_row = self.store.get_feature(feature["id"])
        self.assertEqual(feature_row["status"], "attention")
        self.assertEqual(feature_row["needs_attention"], 1)
        self.assertIn("[attention]", feature_row["description"])
        self.assertIn("docs", feature_row["description"])

    def test_stopped_step_sends_feature_to_attention(self):
        # A user-stopped step follows the same rule as a
        # failed one — attention, not complete.
        feature = self.make_feature()
        card = self.make_card(feature["id"], column="wip")

        def responder(index, call):
            if call["instructions"] == "Check the lint.":
                return FakeResult("stopped", "user stopped the run")
            return None

        self.coordinator._agent_runner = FakeAgentRunner(responder)
        self.start_handoff()
        self.coordinator.on_card_done(
            self.store.move_card(card["id"], "done", reason="scheduler"))
        self.assertTrue(self.wait_for(
            lambda: "[attention]" in
            (self.store.get_feature(feature["id"])["description"] or "")))
        runs = self.store.list_pipeline_runs(feature["id"])
        self.assertEqual(runs[0]["status"], "stopped")
        feature_row = self.store.get_feature(feature["id"])
        self.assertEqual(feature_row["status"], "attention")
        self.assertEqual(feature_row["needs_attention"], 1)
        self.assertIn("[attention]", feature_row["description"])

    def test_failed_run_then_rollup_reevaluation_does_not_complete(self):
        # Regression: the observed sequence — a failed run
        # leaves the feature in attention, then a rollup re-evaluation
        # (a re-fired on_card_done) must not complete it.
        feature = self.make_feature()
        card = self.make_card(feature["id"], column="wip")

        def responder(index, call):
            if call["instructions"] == "Check the docs.":
                return FakeResult("failed", "docs step exploded")
            return None

        self.coordinator._agent_runner = FakeAgentRunner(responder)
        self.start_handoff()
        self.coordinator.on_card_done(
            self.store.move_card(card["id"], "done", reason="scheduler"))
        self.assertTrue(self.wait_for(
            lambda: self.store.get_feature(feature["id"])["status"]
            == "attention"))
        # The rollup re-fires (e.g. the card is re-done): the feature
        # is not running, so no new round starts and nothing completes.
        self.coordinator.on_card_done(
            self.store.move_card(card["id"], "done", reason="scheduler"))
        time.sleep(0.1)
        self.assertEqual(self.store.get_feature(feature["id"])["status"],
                         "attention")
        self.assertEqual(len(self.store.list_pipeline_runs(feature["id"])),
                         1)
        # The completion guard itself refuses the transition.
        with self.assertRaises(ValueError):
            self.coordinator.set_feature_status(feature["id"], "complete")
        self.assertEqual(self.store.get_feature(feature["id"])["status"],
                         "attention")

    def test_refresh_attention_keeps_flag_after_failed_run(self):
        # The housekeeping refresh must not clear the flag
        # while the latest pipeline run is failed/stopped/running, even
        # when no goal card is failed.
        feature = self.make_feature()
        self.store.create_pipeline_run(feature["id"], 1)
        run_id = self.store.list_pipeline_runs(feature["id"])[0]["id"]
        self.store.finish_pipeline_run(run_id, "failed",
                                       outcome="step lint: failed")
        self.store.update_feature(feature["id"], needs_attention=1)
        self.coordinator.refresh_attention()
        self.assertEqual(
            self.store.get_feature(feature["id"])["needs_attention"], 1)
        # A clean latest run clears the flag as before.
        run_id2 = self.store.create_pipeline_run(feature["id"], 2)
        self.store.finish_pipeline_run(run_id2, "complete",
                                       outcome="clean")
        self.coordinator.refresh_attention()
        self.assertEqual(
            self.store.get_feature(feature["id"])["needs_attention"], 0)


class EmptyPipelineTest(CoordinatorTestBase):
    """A pipeline with no review steps is a no-op round.

    With an empty ``reviewPipeline`` there are no findings to
    consolidate, so the consolidation agent never runs: the round
    completes clean with zero agent calls and the feature completes.
    """

    def test_empty_pipeline_completes_without_any_agent_call(self):
        self.settings["reviewPipeline"] = []
        feature = self.make_feature()
        card = self.make_card(feature["id"], column="wip")
        runner = FakeAgentRunner()
        self.coordinator._agent_runner = runner
        self.start_handoff()
        self.coordinator.on_card_done(
            self.store.move_card(card["id"], "done", reason="scheduler"))
        # The feature moved to reviewing; the no-op round completed it.
        self.assertTrue(self.wait_for(
            lambda: self.store.get_feature(feature["id"])["status"]
            == "complete"))
        # No agent ran at all — not even the consolidation agent.
        self.assertEqual(runner.calls, [])
        runs = self.store.list_pipeline_runs(feature["id"])
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]["status"], "complete")
        self.assertEqual(runs[0]["outcome"], "clean")
        # No pipeline steps were recorded (no review steps, no
        # consolidation step).
        self.assertEqual(self.store.list_pipeline_steps(runs[0]["id"]), [])
        # No proposals were recorded, so nothing materialized.
        self.assertEqual(
            self.store.list_proposals(feature_id=feature["id"]), [])
        # The status transitions are recorded in the feature history.
        history = self.store.feature_history(feature["id"])
        transitions = [(row["from_column"], row["to_column"])
                       for row in history if row["reason"] == "status"]
        self.assertIn(("running", "reviewing"), transitions)
        self.assertIn(("reviewing", "complete"), transitions)


class PipelineStepTokenTest(CoordinatorTestBase):
    """Regression: a step's ``tokens`` is tokens, not iterations.

    The coordinator used to pass ``tokens=result.iterations`` into
    ``finish_pipeline_step``, so every pipeline step line in the Runs UI
    reported the agent run's iteration count as a token count. The step
    now stores the runner's summed token usage (and ``None`` when the
    endpoint reported no usage).
    """

    def test_review_and_consolidation_steps_store_token_totals(self):
        feature = self.make_feature()
        card = self.make_card(feature["id"], column="wip")

        def responder(index, call):
            # Deliberately different iteration counts from token totals:
            # the old bug would have written 1 (or 2) into ``tokens``.
            tokens = 1200 if call["proposal_context"] is None else 800
            return FakeResult("complete", tokens=tokens)

        self.coordinator._agent_runner = FakeAgentRunner(responder)
        self.start_handoff()
        self.coordinator.on_card_done(
            self.store.move_card(card["id"], "done", reason="scheduler"))
        self.assertTrue(self.wait_for(
            lambda: len(self.store.list_pipeline_runs(feature["id"])) == 1
            and self.store.get_feature(feature["id"])["status"]
            == "complete"))

        runs = self.store.list_pipeline_runs(feature["id"])
        steps = self.store.list_pipeline_steps(runs[0]["id"])
        self.assertEqual([s["name"] for s in steps],
                         ["lint", "docs", "consolidation"])
        self.assertEqual([s["tokens"] for s in steps],
                         [1200, 1200, 800])
        # The iteration count is not smuggled into the tokens column.
        self.assertTrue(all(s["tokens"] != 1 for s in steps))

    def test_step_tokens_are_null_when_the_runner_reports_no_usage(self):
        feature = self.make_feature()
        card = self.make_card(feature["id"], column="wip")
        self.coordinator._agent_runner = FakeAgentRunner()
        self.start_handoff()
        self.coordinator.on_card_done(
            self.store.move_card(card["id"], "done", reason="scheduler"))
        self.assertTrue(self.wait_for(
            lambda: len(self.store.list_pipeline_runs(feature["id"])) == 1
            and self.store.get_feature(feature["id"])["status"]
            == "complete"))

        runs = self.store.list_pipeline_runs(feature["id"])
        steps = self.store.list_pipeline_steps(runs[0]["id"])
        self.assertTrue(steps)
        self.assertTrue(all(s["tokens"] is None for s in steps))


class StepProgressStepsTest(CoordinatorTestBase):
    """A step's ``progressSteps`` reaches the injected agent runner."""

    def test_step_progress_steps_reach_the_runner(self):
        self.settings["reviewPipeline"] = [
            {"name": "lint", "systemPrompt": "Check the lint.",
             "progressSteps": 3},
            {"name": "docs", "systemPrompt": "Check the docs."},
        ]
        feature = self.make_feature()
        card = self.make_card(feature["id"], column="wip")
        runner = FakeAgentRunner()
        self.coordinator._agent_runner = runner
        self.start_handoff()
        self.coordinator.on_card_done(
            self.store.move_card(card["id"], "done", reason="scheduler"))
        self.assertTrue(self.wait_for(
            lambda: len(self.store.list_pipeline_runs(feature["id"])) == 1
            and self.store.get_feature(feature["id"])["status"]
            == "complete"))
        # lint carries progressSteps=3; docs has none (None = no phase);
        # consolidation has no step config (None).
        self.assertEqual([c["progress_steps"] for c in runner.calls],
                         [3, None, None])


class RoundCapTest(CoordinatorTestBase):
    def test_round_cap_with_findings_goes_to_attention(self):
        feature = self.make_feature()
        # A failed card keeps findings present across rounds.
        self.make_card(feature["id"], title="broken", column="failed")
        self.start_coordinator()
        # Rounds 1 and 2 run (the cap is 2). The fake runner proposes
        # nothing, so each round is clean and completes the feature;
        # the coordinator re-enters reviewing before each round, exactly
        # as a real rollup would.
        for _ in range(2):
            self.store.update_feature(feature["id"], status="reviewing")
            self.coordinator.run_pipeline(feature["id"])
            self.assertEqual(
                self.store.get_feature(feature["id"])["status"],
                "complete")
        # Round 3 exceeds the cap (maxPipelineRounds = 2): the run is
        # recorded, the feature goes to attention, no more rounds run.
        # (The feature must be reviewing for a round to start; a real
        # rollup would have put it there.)
        self.store.update_feature(feature["id"], status="reviewing")
        self.coordinator.run_pipeline(feature["id"])
        runs = self.store.list_pipeline_runs(feature["id"])
        self.assertEqual(len(runs), 3)
        self.assertEqual(runs[2]["outcome"], "cap")
        self.assertEqual(runs[2]["status"], "complete")
        feature_row = self.store.get_feature(feature["id"])
        self.assertEqual(feature_row["status"], "attention")
        self.assertEqual(feature_row["needs_attention"], 1)
        self.assertIn("[attention]", feature_row["description"])
        # A further round does nothing: the feature is not reviewing.
        self.assertIsNone(self.coordinator.run_pipeline(feature["id"]))
        self.assertEqual(len(self.store.list_pipeline_runs(feature["id"])), 3)
        # The queue is blocked while the feature needs attention.
        other = self.make_feature(title="other")
        self.assertFalse(self.coordinator.card_eligible(
            self.make_card(other["id"])))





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

    def test_attention_status_keeps_flag_until_user_moves_feature(self):
        feature = self.make_feature()
        self.store.update_feature(feature["id"], status="attention",
                                  needs_attention=1)
        self.start_coordinator()
        # No failed cards, but the status is attention: the flag stays
        # until the user moves the feature back (their decision).
        self.assertTrue(self.wait_for(lambda: True, timeout=0.1))
        self.assertEqual(
            self.store.get_feature(feature["id"])["needs_attention"], 1)


if __name__ == "__main__":
    unittest.main()
