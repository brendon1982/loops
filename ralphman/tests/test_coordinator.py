#!/usr/bin/env python3
"""Unit tests for the feature coordinator (ralphman/coordinator.py).

The agent runner is injected as a fake, so no network, no model, and no
subprocesses are involved. The board store is a real ``BoardStore`` in a
temp dir (the pipeline/proposal tables are part of the contract under
test).

Run with:  python -m unittest ralphman.tests.test_coordinator -v
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "migrations"))

try:
    from ralphman import migrations
except ImportError:  # running with ralphman/ itself on sys.path
    import migrations

import board_migrations  # noqa: E402,F401  (registers the schemas)
import coordinator as coordinator_module  # noqa: E402
# The coordinator imports the package-qualified ``ralphman.events_log``
# (its try-branch succeeds whenever the parent dir is importable), so
# the top-level ``events_log`` and the coordinator's module can be two
# distinct module objects with separate ``_default_log`` globals.
# Alias the coordinator's object so ``set_default_log`` below reaches
# the coordinator's publishes (goal 32 handoff included).
events_log = coordinator_module.events_log  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from db_template import BoardTemplateMixin  # noqa: E402
from coordinator import (  # noqa: E402
    GOAL_TEXT_TEMPLATE,
    PIPELINE_INTERRUPTED_EVENT,
    RECOVERY_ERROR,
    Coordinator,
)
from pipeline_consumer import PipelineConsumer  # noqa: E402
from scheduler import Scheduler  # noqa: E402


class FakeResult:
    """Stand-in for ralphman.agent.runner.AgentResult."""

    def __init__(self, status: str, error: str = "", *, tokens=None):
        self.status = status
        self.error = error
        self.iterations = 1
        self.steps = 1
        #: The run's summed token usage (goal 65); distinct from
        #: ``iterations``.
        self.tokens = tokens


class FakeAgentRunner:
    """Scripted agent runner for the coordinator's pipeline runs.

    Every call is recorded as a dict of the keyword arguments the
    coordinator passes (``registry``, ``proposal_context``,
    ``goal_text``, ...). The scripted result for a call is chosen by
    the ``responder`` callable ``(call_index, call) -> FakeResult |
    str``; a string result is treated as ``FakeResult(string)``. When
    the responder returns None the call performs no side effect and
    returns ``FakeResult("complete")``.
    """

    def __init__(self, responder=None):
        self.responder = responder or (lambda index, call: None)
        self.calls = []
        self._lock = threading.Lock()

    def __call__(self, goal_text, instructions, sink, settings,
                 cancel_event, *, model=None, max_iterations=None,
                 max_steps=None, registry=None, proposal_context=None,
                 workspace=None):
        with self._lock:
            call = {
                "goal_text": goal_text,
                "instructions": instructions,
                "sink": sink,
                "settings": settings,
                "cancel_event": cancel_event,
                "model": model,
                "max_iterations": max_iterations,
                "max_steps": max_steps,
                "registry": registry,
                "proposal_context": proposal_context,
                "workspace": workspace,
            }
            index = len(self.calls)
            self.calls.append(call)
        result = self.responder(index, call)
        if result is None:
            return FakeResult("complete")
        if isinstance(result, str):
            return FakeResult(result)
        return result


class CoordinatorTestBase(BoardTemplateMixin, unittest.TestCase):
    # NOTE: this module deliberately keeps the WAL default (no
    # ``journal_mode="OFF"`` seam). The coordinator's pipeline steps
    # touch the board database concurrently (store + sink + agent
    # responder), and ``PRAGMA journal_mode=OFF`` is unsafe on a
    # database that is being read/written concurrently — it fails
    # with "database is locked". The WAL default matches production
    # behaviour; the module's cost is sqlite churn, not the
    # server/sleep patterns the other modules had.
    template_journal_mode = None

    def setUp(self):
        super().setUp()
        # Point the durable event log (goal 27) at this test's board db
        # so the coordinator's pipeline publishes write durable rows
        # into the throwaway database instead of the real data/board.db.
        # This module keeps the WAL default, so the log does too.
        self.log = events_log.EventLog(self.board_path)
        events_log.set_default_log(self.log)
        self.settings = {
            "reviewPipeline": [
                {"name": "lint", "systemPrompt": "Check the lint."},
                {"name": "docs", "systemPrompt": "Check the docs."},
            ],
            "maxPipelineRounds": 2,
        }
        self.coordinator = Coordinator(
            self.store,
            agent_runner=FakeAgentRunner(),
            settings_provider=lambda: self.settings,
            board_path=self.board_path,
            workspace=self.tmpdir,
            refresh_interval=0.02,
        )
        # Goal 32: the pipeline consumer is the handoff thread — it
        # reads ``feature.reviewable`` events off the durable queue and
        # runs the pipelines. Tests start it explicitly (like the
        # coordinator's housekeeping thread) so the rollup hook itself
        # stays synchronous and assertable.
        self.consumer = PipelineConsumer(
            self.coordinator, event_log=self.log, poll_interval=0.02)

    def tearDown(self):
        self.consumer.stop()
        events_log.set_default_log(None)
        self.coordinator.stop()
        super().tearDown()

    # -- helpers -----------------------------------------------------------

    def make_feature(self, title="Feature", status="running",
                     position=None) -> dict:
        return self.store.create_feature(title, status=status,
                                         position=position)

    def make_card(self, feature_id=None, title="Card",
                  column="todo") -> dict:
        return self.store.create_card(title, column=column,
                                      feature_id=feature_id)

    def wait_for(self, predicate, timeout: float = 5.0) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            if predicate():
                return True
            time.sleep(0.01)
        return False

    def start_coordinator(self):
        self.coordinator.start()
        self.assertTrue(self.wait_for(lambda: self.coordinator.is_running))

    def start_consumer(self):
        """Start the goal 32 pipeline consumer (idempotent helper)."""
        self.consumer.start()
        self.assertTrue(self.wait_for(lambda: self.consumer.is_running))

    def start_handoff(self):
        """Start the coordinator and the pipeline consumer together."""
        self.start_coordinator()
        self.start_consumer()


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
        # consumer thread (goal 32) and the clean round completed it.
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
        # Goal 24: the failed run sends the feature to attention with
        # the flag set and an explanatory note — never complete, never
        # left sitting in reviewing.
        feature_row = self.store.get_feature(feature["id"])
        self.assertEqual(feature_row["status"], "attention")
        self.assertEqual(feature_row["needs_attention"], 1)
        self.assertIn("[attention]", feature_row["description"])
        self.assertIn("docs", feature_row["description"])

    def test_stopped_step_sends_feature_to_attention(self):
        # Goal 24: a user-stopped step follows the same rule as a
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
        # Goal 24 regression: the observed sequence — a failed run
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
        # Goal 24: the housekeeping refresh must not clear the flag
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


class PipelineStepTokenTest(CoordinatorTestBase):
    """Goal 65 regression: a step's ``tokens`` is tokens, not iterations.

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


class FailureFlagTest(CoordinatorTestBase):
    def test_goal_failure_flags_attention_and_flag_clears(self):
        feature = self.make_feature()
        card = self.make_card(feature["id"], column="wip")
        self.start_coordinator()
        self.coordinator.on_card_failed(
            self.store.move_card(card["id"], "failed", reason="scheduler"))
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


class EligibilityTest(CoordinatorTestBase):
    def test_plain_cards_always_eligible(self):
        plain = self.make_card(title="plain")
        self.assertTrue(self.coordinator.card_eligible(plain))

    def test_feature_scoped_card_eligible_only_when_feature_running(self):
        feature = self.make_feature()
        card = self.make_card(feature["id"])
        self.assertTrue(self.coordinator.card_eligible(card))
        self.store.update_feature(feature["id"], status="draft")
        self.assertFalse(self.coordinator.card_eligible(card))

    def test_attention_feature_blocks_the_whole_queue(self):
        blocked = self.make_feature(title="blocked", status="attention")
        other = self.make_feature(title="other")
        other_card = self.make_card(other["id"])
        self.assertFalse(self.coordinator.card_eligible(other_card))
        self.assertTrue(self.coordinator.card_eligible(
            self.make_card(title="plain")))

    def test_reviewing_feature_blocks_the_whole_queue(self):
        reviewing = self.make_feature(title="reviewing", status="reviewing")
        other = self.make_feature(title="other")
        other_card = self.make_card(other["id"])
        self.assertFalse(self.coordinator.card_eligible(other_card))

    def test_needs_attention_flag_blocks_the_whole_queue(self):
        # Goal 21: a failed goal keeps the feature ``running`` but sets
        # the ``needs_attention`` flag; the flag blocks the whole queue
        # (same feature and other features), like the status block.
        feature = self.make_feature()
        self.store.update_feature(feature["id"], needs_attention=1)
        goal = self.make_card(feature["id"])
        self.assertFalse(self.coordinator.card_eligible(goal))
        other = self.make_feature(title="other")
        self.assertFalse(self.coordinator.card_eligible(
            self.make_card(other["id"])))
        # Plain cards keep today's behaviour: always eligible.
        self.assertTrue(self.coordinator.card_eligible(
            self.make_card(title="plain")))

    def test_halt_lifts_when_flag_clears(self):
        # The flag clears automatically once no ``failed`` cards remain
        # (refresh_attention); the halt lifts with it — no manual
        # unblocking action.
        feature = self.make_feature()
        failed = self.make_card(feature["id"], title="failed goal",
                                column="wip")
        self.store.move_card(failed["id"], "failed", reason="scheduler")
        self.store.update_feature(feature["id"], needs_attention=1)
        goal = self.make_card(feature["id"], title="next goal")
        self.assertFalse(self.coordinator.card_eligible(goal))
        # The user resolves the failed card; the refresh clears the
        # flag and the queue unblocks.
        self.store.move_card(failed["id"], "todo", reason="user")
        self.coordinator.refresh_attention()
        self.assertEqual(
            self.store.get_feature(feature["id"])["needs_attention"], 0)
        self.assertTrue(self.coordinator.card_eligible(goal))

    def test_order_key_prefers_older_features_fifo(self):
        old = self.make_feature(title="old", position=1.0)
        new = self.make_feature(title="new", position=2.0)
        old_card = self.make_card(old["id"], title="old card")
        new_card = self.make_card(new["id"], title="new card")
        plain = self.make_card(title="plain")
        self.assertLess(self.coordinator.feature_order_key(old_card),
                        self.coordinator.feature_order_key(new_card))
        # Plain cards sort among themselves by their own position.
        self.assertEqual(self.coordinator.feature_order_key(plain),
                         (0.0, plain["position"], plain["id"]))

    def test_scheduler_picks_older_feature_first(self):
        old = self.make_feature(title="old", position=1.0)
        new = self.make_feature(title="new", position=2.0)
        old_card = self.make_card(old["id"], title="old card")
        new_card = self.make_card(new["id"], title="new card")
        runner_calls = []

        def loop_runner(card, cancel_event):
            runner_calls.append(card["id"])
            return FakeResult("complete")

        scheduler = Scheduler(
            self.store, loop_runner, poll_interval=0.01,
            eligibility=self.coordinator.card_eligible,
            order_key=self.coordinator.feature_order_key)
        scheduler.start()
        try:
            self.assertTrue(self.wait_for(
                lambda: self.store.get_card(new_card["id"])["column"]
                == "done"))
            # Wait until both cards are done: the assertion below
            # compares the full call list, so it must not race the
            # scheduler's second loop iteration.
            self.assertTrue(self.wait_for(
                lambda: self.store.get_card(old_card["id"])["column"]
                == "done"))
        finally:
            scheduler.stop()
        # The older feature's goal ran first, even though the newer
        # feature's card has the lower board position.
        self.assertEqual(runner_calls, [old_card["id"], new_card["id"]])


class RecoveryTest(CoordinatorTestBase):
    def test_stale_reviewing_feature_is_recovered(self):
        feature = self.make_feature(status="reviewing")
        run_id = self.store.create_pipeline_run(feature["id"], 1)
        recovered = self.coordinator.recover()
        self.assertEqual(recovered, [feature["id"]])
        run = self.store.get_pipeline_run(run_id)
        self.assertEqual(run["status"], "failed")
        self.assertEqual(run["outcome"], RECOVERY_ERROR)
        feature_row = self.store.get_feature(feature["id"])
        self.assertEqual(feature_row["needs_attention"], 1)
        self.assertIn(RECOVERY_ERROR, feature_row["description"])
        # No auto re-run: the feature stays reviewing, no new run.
        self.assertEqual(feature_row["status"], "reviewing")
        self.assertEqual(len(self.store.list_pipeline_runs(feature["id"])), 1)

    def test_recovery_ignores_other_statuses(self):
        running = self.make_feature(title="running", status="running")
        self.store.create_pipeline_run(running["id"], 1)
        self.assertEqual(self.coordinator.recover(), [])
        self.assertEqual(
            self.store.get_pipeline_run(
                self.store.list_pipeline_runs(running["id"])[0]["id"]
            )["status"], "running")

    def test_recovery_publishes_pipeline_interrupted_event(self):
        # Goal 33 (Option A): the interrupted run is failed + flagged
        # attention (the existing semantics) AND a durable
        # ``pipeline.interrupted`` event is published so the UI/agent
        # can see what happened and a re-run is one action away.
        feature = self.make_feature(status="reviewing")
        run_id = self.store.create_pipeline_run(feature["id"], 1)
        self.coordinator.recover()
        rows = self.log.read_events(
            "recovery-test", channel="feature-%s" % feature["id"])
        interrupted = [r for r in rows
                       if r["payload"].get("type") == PIPELINE_INTERRUPTED_EVENT]
        self.assertEqual(len(interrupted), 1)
        payload = interrupted[0]["payload"]
        self.assertEqual(payload["featureId"], feature["id"])
        self.assertEqual(payload["runId"], run_id)
        self.assertEqual(payload["round"], 1)
        self.assertEqual(payload["outcome"], RECOVERY_ERROR)
        # The board channel also carries the event (the
        # ``{type, data}`` convention), so the board view reconciles.
        board_rows = self.log.read_events(
            "recovery-test", channel="board")
        self.assertTrue(any(
            r["payload"].get("type") == PIPELINE_INTERRUPTED_EVENT
            for r in board_rows))

    def test_recovery_resets_lagging_consumer_cursors(self):
        # Goal 33 cursor hygiene: a cursor behind the pruned window is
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
    def test_stopped_coordinator_does_not_run_pipelines(self):
        feature = self.make_feature()
        card = self.make_card(feature["id"], column="wip")
        # Not started: on_card_done still moves the feature to
        # reviewing (the rollup transition), but run_pipeline is gated
        # on is_running, so no pipeline run happens.
        self.coordinator.on_card_done(
            self.store.move_card(card["id"], "done", reason="scheduler"))
        self.assertEqual(self.store.get_feature(feature["id"])["status"],
                         "reviewing")
        self.assertEqual(self.store.list_pipeline_runs(feature["id"]), [])
        self.assertIsNone(self.coordinator.run_pipeline(feature["id"]))

    def test_started_coordinator_resumes(self):
        feature = self.make_feature()
        card = self.make_card(feature["id"], column="wip")
        self.coordinator.on_card_done(
            self.store.move_card(card["id"], "done", reason="scheduler"))
        self.assertEqual(self.store.list_pipeline_runs(feature["id"]), [])
        self.start_coordinator()
        # A second rollup (the feature is reviewing again) runs the
        # pipeline now that the coordinator is running.
        self.coordinator.run_pipeline(feature["id"])
        runs = self.store.list_pipeline_runs(feature["id"])
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]["outcome"], "clean")


class SchedulerIntegrationTest(CoordinatorTestBase):
    def test_scheduler_hooks_drive_rollup_end_to_end(self):
        feature = self.make_feature()
        card = self.make_card(feature["id"], column="todo")
        self.start_handoff()
        scheduler = Scheduler(
            self.store,
            lambda card_arg, cancel_event: FakeResult("complete"),
            poll_interval=0.01,
            eligibility=self.coordinator.card_eligible,
            order_key=self.coordinator.feature_order_key,
            on_card_done=self.coordinator.on_card_done,
            on_card_failed=self.coordinator.on_card_failed)
        scheduler.start()
        try:
            # The goal loop completes; the rollup hook fires inline on
            # the scheduler thread (publishing the handoff event) and
            # the consumer thread runs the clean round.
            self.assertTrue(self.wait_for(
                lambda: self.store.get_feature(feature["id"])["status"]
                == "complete"))
            self.assertTrue(self.wait_for(
                lambda: self.store.get_card(card["id"])["column"] == "done"))
        finally:
            scheduler.stop()
        runs = self.store.list_pipeline_runs(feature["id"])
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]["outcome"], "clean")

    def test_failed_goal_halts_queue_until_flag_clears(self):
        # Goal 21: goal 1 of a feature fails; goal 2 of the same
        # feature must NOT start while the ``needs_attention`` flag is
        # set. Once the user resolves the failed card (the flag then
        # clears automatically), the halt lifts and the queue drains.
        feature = self.make_feature()
        card1 = self.make_card(feature["id"], title="goal 1")
        card2 = self.make_card(feature["id"], title="goal 2")
        self.start_coordinator()
        calls = []

        def loop_runner(card, cancel_event):
            calls.append(card["id"])
            if card["id"] == card1["id"]:
                return FakeResult("failed", error="boom")
            return FakeResult("complete")

        scheduler = Scheduler(
            self.store, loop_runner, poll_interval=0.01,
            eligibility=self.coordinator.card_eligible,
            order_key=self.coordinator.feature_order_key,
            on_card_done=self.coordinator.on_card_done,
            on_card_failed=self.coordinator.on_card_failed)
        scheduler.start()
        try:
            # Goal 1 fails; the flag is set and the queue halts.
            self.assertTrue(self.wait_for(
                lambda: self.store.get_card(card1["id"])["column"]
                == "failed"))
            self.assertTrue(self.wait_for(
                lambda: self.store.get_feature(feature["id"])
                ["needs_attention"] == 1))
            # Goal 2 does not start while the flag is set.
            time.sleep(0.2)
            self.assertEqual(calls, [card1["id"]])
            self.assertEqual(self.store.get_card(card2["id"])["column"],
                             "todo")
            # The user resolves the failed goal: the flag clears and
            # the halt lifts; the queue drains (goal 2 runs — the
            # resolved card is re-queued at the end of the column, so
            # goal 2's lower position wins the FIFO pick).
            self.store.move_card(card1["id"], "todo", reason="user")
            self.assertTrue(self.wait_for(
                lambda: self.store.get_card(card2["id"])["column"]
                == "done"))
        finally:
            scheduler.stop()
        # Goal 2 ran only after the halt lifted (goal 1 first, then
        # goal 2 — the resolved card is re-queued at the end of the
        # column, so goal 2's lower position wins the FIFO pick). The
        # resolved card1 may be re-picked after the assertion window;
        # only the first two calls are asserted.
        self.assertEqual(calls[:2], [card1["id"], card2["id"]])


class HandoffTest(CoordinatorTestBase):
    """Goal 32: the scheduler-to-coordinator handoff via the queue."""

    def test_rollup_publishes_reviewable_and_consumer_runs_pipeline(self):
        # The rollup hook publishes ``feature.reviewable`` and returns
        # immediately; the pipeline runs on the consumer thread, not
        # the caller's (scheduler) thread.
        feature = self.make_feature()
        card = self.make_card(feature["id"], column="wip")
        self.start_coordinator()  # coordinator only — no consumer yet
        caller_thread = threading.current_thread()
        run_threads = []
        original_run = self.coordinator.run_pipeline

        def spy_run(feature_id):
            run_threads.append(threading.current_thread())
            return original_run(feature_id)

        self.coordinator.run_pipeline = spy_run
        self.coordinator.on_card_done(
            self.store.move_card(card["id"], "done", reason="scheduler"))
        # The hook returned synchronously: the feature is reviewing,
        # the event is on the durable queue, and no run has started.
        self.assertEqual(self.store.get_feature(feature["id"])["status"],
                         "reviewing")
        rows = self.log.read_events("peek", after_seq=0,
                                    channel=events_log.FEATURE_REVIEWABLE_TOPIC)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["payload"]["featureId"], feature["id"])
        self.assertEqual(rows[0]["payload"]["cardId"], card["id"])
        self.assertEqual(run_threads, [])
        # Starting the consumer runs the pipeline — on the consumer
        # thread, never on the caller's (scheduler) thread.
        self.start_consumer()
        self.assertTrue(self.wait_for(
            lambda: self.store.get_feature(feature["id"])["status"]
            == "complete"))
        self.assertEqual(len(run_threads), 1)
        self.assertIsNot(run_threads[0], caller_thread)
        self.assertEqual(run_threads[0].name, "ralphman-pipeline-consumer")
        # The event was acked: the consumer's cursor advanced past it
        # (a read from the consumer's own cursor returns nothing).
        self.assertTrue(self.wait_for(
            lambda: self.log.read_events(
                "pipeline-consumer",
                channel=events_log.FEATURE_REVIEWABLE_TOPIC) == []))

    def test_two_rollups_for_same_feature_never_run_concurrently(self):
        # Ordering decision (goal 32): queue, no coalescing. Two
        # ``feature.reviewable`` events for the same feature are
        # processed strictly one at a time — the consumer thread's
        # sequential loop is the primary ordering, ``_pipeline_lock``
        # the backstop. Either way, two concurrent runs are impossible.
        feature = self.make_feature()
        card = self.make_card(feature["id"], column="wip")
        self.start_coordinator()
        active = []
        max_active = []
        state_lock = threading.Lock()
        original_run = self.coordinator.run_pipeline

        def slow_run(feature_id):
            with state_lock:
                active.append(feature_id)
                max_active.append(len(active))
            time.sleep(0.15)
            result = original_run(feature_id)
            with state_lock:
                active.remove(feature_id)
            return result

        self.coordinator.run_pipeline = slow_run
        self.coordinator.on_card_done(
            self.store.move_card(card["id"], "done", reason="scheduler"))
        # A second rollup for the same feature: the feature is
        # ``reviewing`` now, so the hook itself is a no-op — publish a
        # second event directly to exercise the consumer's ordering.
        events_log.publish(
            events_log.FEATURE_REVIEWABLE_TOPIC,
            events_log.FEATURE_REVIEWABLE_TOPIC,
            {"type": events_log.FEATURE_REVIEWABLE_TOPIC,
             "featureId": feature["id"], "cardId": card["id"]})
        self.start_consumer()
        self.assertTrue(self.wait_for(
            lambda: self.store.get_feature(feature["id"])["status"]
            == "complete"))
        # Both events were consumed (the second is a no-op run: the
        # feature is no longer reviewing), but never concurrently —
        # the max concurrent count never exceeded one.
        self.assertTrue(self.wait_for(
            lambda: len(max_active) == 2))
        self.assertTrue(all(count == 1 for count in max_active))
        self.assertEqual(len(self.store.list_pipeline_runs(feature["id"])), 1)


class PipelineEventPublishTest(CoordinatorTestBase):
    """The sink's on_event hook publishes raw rows on the feature channel.

    Goal 16: the board UI appends live transcript events from the
    ``feature-<id>`` SSE channel, so every ``pipeline_events`` row the
    sink writes must also be published as a ``pipeline_event`` (and
    mirrored on the board channel wrapped as ``{type, data}``).
    """

    def _drain(self, q):
        events = []
        while True:
            try:
                events.append(q.get_nowait())
            except Exception:
                return events

    def test_sink_events_publish_on_feature_and_board_channels(self):
        import events as event_bus_module
        feature = self.make_feature()
        card = self.make_card(feature["id"], column="wip")
        feature_channel = "feature-" + feature["id"]
        feature_q = event_bus_module.bus.subscribe(feature_channel)
        board_q = event_bus_module.bus.subscribe("board")

        def responder(index, call):
            call["sink"].emit(1, "model_message", 0,
                              {"text": "hello from step %d" % index},
                              time.time())
            return None

        self.coordinator._agent_runner = FakeAgentRunner(responder)
        self.start_handoff()
        self.coordinator.on_card_done(
            self.store.move_card(card["id"], "done", reason="scheduler"))
        self.assertTrue(self.wait_for(
            lambda: self.store.get_feature(feature["id"])["status"]
            == "complete"))

        feature_events = self._drain(feature_q)
        board_events = self._drain(board_q)
        try:
            event_bus_module.bus.unsubscribe(feature_channel, feature_q)
            event_bus_module.bus.unsubscribe("board", board_q)
        except Exception:
            pass

        rows = [e for e in feature_events if e["type"] == "pipeline_event"]
        self.assertTrue(rows, "no pipeline_event publishes on the feature "
                              "channel: %r" % (feature_events,))
        # One row per emitted event: the lint step, the docs step, and
        # the consolidation step each emit exactly one.
        self.assertEqual(len(rows), 3)
        payloads = [e["payload"] for e in rows]
        self.assertEqual([p["kind"] for p in payloads],
                         ["model_message"] * 3)
        self.assertEqual([p["iteration"] for p in payloads], [1, 1, 1])
        self.assertEqual([p["payload"]["text"] for p in payloads],
                         ["hello from step 0", "hello from step 1",
                          "hello from step 2"])
        # The seq values are the real pipeline_events row ids, in order.
        seqs = [p["seq"] for p in payloads]
        self.assertEqual(seqs, sorted(seqs))
        self.assertEqual(len(set(seqs)), 3)
        # The camelCase shape the board UI reads.
        for p in payloads:
            self.assertEqual(p["featureId"], feature["id"])
            self.assertIn("runId", p)
            self.assertIn("stepId", p)
            self.assertIn("created", p)
        # The rows match what the sink actually wrote to board.db.
        run_id = self.store.list_pipeline_runs(feature["id"])[0]["id"]
        stored = self.coordinator._agent_runner.calls[0]["sink"].events()
        self.assertEqual([p["seq"] for p in payloads],
                         [row["seq"] for row in stored])
        # The board channel mirrors each row wrapped as {type, data}.
        mirrors = [e["payload"] for e in board_events
                   if e["type"] == "pipeline_event"]
        self.assertEqual(len(mirrors), 3)
        for mirror in mirrors:
            self.assertEqual(mirror["type"], "pipeline_event")
            self.assertEqual(mirror["data"]["featureId"], feature["id"])

    def test_publish_failure_does_not_break_the_run(self):
        import events as event_bus_module
        feature = self.make_feature()
        card = self.make_card(feature["id"], column="wip")
        feature_channel = "feature-" + feature["id"]

        def responder(index, call):
            call["sink"].emit(1, "model_message", 0, {"text": "x"},
                              time.time())
            return None

        self.coordinator._agent_runner = FakeAgentRunner(responder)
        self.start_handoff()
        # Break the publish path: the sink's callback must swallow the
        # failure so the pipeline run completes anyway.
        original = self.coordinator._publish_event_row

        def boom(*args, **kwargs):
            raise RuntimeError("bus is down")

        self.coordinator._publish_event_row = boom
        try:
            self.coordinator.on_card_done(
                self.store.move_card(card["id"], "done",
                                     reason="scheduler"))
            self.assertTrue(self.wait_for(
                lambda: self.store.get_feature(feature["id"])["status"]
                == "complete"))
        finally:
            self.coordinator._publish_event_row = original
        self.assertEqual(self.store.get_feature(feature["id"])["status"],
                         "complete")
        # The events still landed in board.db.
        run_id = self.store.list_pipeline_runs(feature["id"])[0]["id"]
        steps = self.store.list_pipeline_steps(run_id)
        self.assertTrue(steps)
        # Every step's sink wrote its event to board.db. (All sinks
        # share one run, so ``events()`` returns every row of the run;
        # one row per step, all model_message.)
        for call in self.coordinator._agent_runner.calls:
            rows = call["sink"].events()
            self.assertEqual(len(rows), len(self.coordinator._agent_runner.calls))
            self.assertTrue(all(row["kind"] == "model_message"
                                for row in rows))


if __name__ == "__main__":
    unittest.main()
