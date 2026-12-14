"""Unit tests for the five feature tools (tools/feature_tools.py).

Covers each tool's happy path, validation errors (empty title, invalid
status, missing ids, bad limits), unknown-feature errors, and the
registry dispatch — including ``goal_create`` with ``feature_id`` and
the loop registry's blindness to feature tools.

Run with:  python -m unittest tools.test_feature_tools -v
"""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.db_template import (  # noqa: E402
    BoardToolTemplateMixin,
    ShellDetectionMixin,
)
from tools.chat_registry import execute_tool  # noqa: E402
from tools.feature_tools import (  # noqa: E402
    feature_create,
    feature_delete,
    feature_list,
    feature_read,
    feature_update,
)
from tools.feature_pipeline_tools import (  # noqa: E402
    feature_pipeline,
    pipeline_events,
)
from tools.loop_registry_v2 import execute_tool as loop_execute_tool  # noqa: E402

FEATURE_TOOL_NAMES = ("feature_create", "feature_list", "feature_read",
                      "feature_update", "feature_delete", "feature_stop",
                      "feature_pipeline", "pipeline_events")


class FeatureToolTestCase(BoardToolTemplateMixin, ShellDetectionMixin, unittest.TestCase):
    """Base case: a real BoardStore in a temp workspace."""

    # setUp/tearDown come from the shared template harness
    # (tools/db_template.py): one pre-migrated template per class, one
    # copy per test; shell/kind are detected once per class.

    def dispatch(self, name, arguments, execute=None):
        return (execute or execute_tool)(
            name,
            arguments,
            workspace=self.workspace,
            shell=self.shell,
            shell_kind=self.kind,
            timeout=30,
            max_output=8000,
            board_path=self.board_path,
        )

    def _create(self, title="Alpha", **kwargs):
        return self.store.create_feature(title, **kwargs)


class FeatureCreateTests(FeatureToolTestCase):
    def test_happy_path_defaults_to_draft(self):
        result = feature_create(self.store, "New Feature")
        self.assertTrue(result.startswith("created feature:"))
        self.assertIn("New Feature", result)
        self.assertIn("status: draft", result)
        features = self.store.list_features()
        self.assertEqual(len(features), 1)
        self.assertEqual(features[0]["status"], "draft")

    def test_description_and_status(self):
        result = feature_create(self.store, "F", description="d",
                                status="running")
        self.assertIn("status: running", result)
        self.assertIn("d", result)

    def test_empty_title_is_error(self):
        self.assertTrue(feature_create(self.store, "   ").startswith("error:"))

    def test_invalid_status_is_error(self):
        result = feature_create(self.store, "F", status="nonsense")
        self.assertTrue(result.startswith("error:"))
        self.assertIn("invalid status", result)


class FeatureListTests(FeatureToolTestCase):
    def test_empty_board_lists_all_statuses(self):
        result = feature_list(self.store)
        for status in ("draft", "running", "reviewing", "complete",
                       "attention"):
            self.assertIn(f"{status} (0):", result)

    def test_grouped_by_status_in_board_order(self):
        self._create("A")
        self._create("B", status="running")
        result = feature_list(self.store)
        self.assertIn("draft (1):", result)
        self.assertIn("running (1):", result)
        self.assertIn("A", result)
        self.assertIn("B", result)

    def test_status_filter(self):
        self._create("A")
        self._create("B", status="running")
        result = feature_list(self.store, status="running")
        self.assertIn("B", result)
        self.assertNotIn("A", result)

    def test_limit_truncates_with_marker(self):
        for i in range(3):
            self._create("F%d" % i)
        result = feature_list(self.store, limit=2)
        self.assertIn("1 more feature(s) not shown", result)

    def test_invalid_status_is_error(self):
        self.assertTrue(feature_list(self.store, status="nope")
                        .startswith("error:"))

    def test_bad_limit_is_error(self):
        self.assertTrue(feature_list(self.store, limit=0).startswith("error:"))


class FeatureReadTests(FeatureToolTestCase):
    def test_happy_path_includes_goals_and_history(self):
        feature = self._create("Alpha")
        self.store.create_card("Goal One", feature_id=feature["id"])
        self.store.update_feature(feature["id"], status="running")
        result = feature_read(self.store, feature["id"])
        self.assertIn("feature:", result)
        self.assertIn("Alpha", result)
        self.assertIn("goals:", result)
        self.assertIn("Goal One", result)
        self.assertIn("history", result)
        self.assertIn("draft -> running", result)

    def test_no_goals_marker(self):
        feature = self._create("Empty")
        result = feature_read(self.store, feature["id"])
        self.assertIn("(no goals)", result)

    def test_missing_feature_id_is_error(self):
        self.assertTrue(feature_read(self.store, "").startswith("error:"))

    def test_unknown_feature_is_error(self):
        result = feature_read(self.store, "0" * 32)
        self.assertTrue(result.startswith("error:"))

    def test_bad_history_limit_is_error(self):
        feature = self._create("Alpha")
        self.assertTrue(
            feature_read(self.store, feature["id"], history_limit=0)
            .startswith("error:"))


class FeatureUpdateTests(FeatureToolTestCase):
    def test_title_update(self):
        feature = self._create("Old")
        result = feature_update(self.store, feature["id"], title="New")
        self.assertTrue(result.startswith("updated feature:"))
        self.assertIn("New", result)

    def test_status_update_writes_history(self):
        feature = self._create("Alpha")
        feature_update(self.store, feature["id"], status="reviewing")
        history = self.store.feature_history(feature["id"])
        self.assertEqual(history[-1]["to_column"], "reviewing")

    def test_nothing_to_update_is_error(self):
        feature = self._create("Alpha")
        self.assertTrue(
            feature_update(self.store, feature["id"]).startswith("error:"))

    def test_invalid_status_is_error(self):
        feature = self._create("Alpha")
        self.assertTrue(
            feature_update(self.store, feature["id"], status="nope")
            .startswith("error:"))

    def test_unknown_feature_is_error(self):
        self.assertTrue(
            feature_update(self.store, "0" * 32, title="x")
            .startswith("error:"))

    def test_missing_feature_id_is_error(self):
        self.assertTrue(feature_update(self.store, "", title="x")
                        .startswith("error:"))


class FeatureDeleteTests(FeatureToolTestCase):
    def test_happy_path_cascades_non_done_cards(self):
        feature = self._create("Alpha")
        self.store.create_card("Goal One", feature_id=feature["id"])
        done = self.store.create_card("Goal Two", column="done",
                                      feature_id=feature["id"])
        result = feature_delete(self.store, feature["id"])
        self.assertTrue(result.startswith("deleted feature"))
        self.assertEqual(self.store.list_features(), [])
        remaining = [c["id"] for c in self.store.list_cards()]
        self.assertNotIn("Goal One", [c["title"] for c in
                                      self.store.list_cards()])
        self.assertIn(done["id"], remaining)

    def test_history_survives_deletion(self):
        feature = self._create("Alpha")
        self.store.update_feature(feature["id"], status="running")
        feature_delete(self.store, feature["id"])
        self.assertTrue(self.store.feature_history(feature["id"]))

    def test_unknown_feature_is_error(self):
        self.assertTrue(feature_delete(self.store, "0" * 32)
                        .startswith("error:"))

    def test_missing_feature_id_is_error(self):
        self.assertTrue(feature_delete(self.store, "").startswith("error:"))


class GoalCreateFeatureTests(FeatureToolTestCase):
    """goal_create requires a feature_id: every goal has a feature parent."""

    def test_goal_scoped_to_feature(self):
        feature = self._create("Alpha")
        outcome = self.dispatch("goal_create", {
            "title": "Goal One", "feature_id": feature["id"]})
        self.assertIn("created goal:", outcome.result)
        goals = self.store.cards_for_feature(feature["id"])
        self.assertEqual(len(goals), 1)
        self.assertEqual(goals[0]["title"], "Goal One")

    def test_unknown_feature_id_is_error(self):
        outcome = self.dispatch("goal_create", {
            "title": "Goal One", "feature_id": "0" * 32})
        self.assertTrue(outcome.result.startswith("error:"))


class FeaturePipelineTests(FeatureToolTestCase):
    """``feature_pipeline``: runs + steps + proposals, newest first."""

    def _seed(self, title="Pipeline Feature"):
        feature = self._create(title)
        run_one = self.store.create_pipeline_run(feature["id"], 1)
        step_one = self.store.create_pipeline_step(run_one, "review",
                                                   "prompt")
        self.store.finish_pipeline_step(run_one, step_one, "complete",
                                        tokens=100, steps=2)
        self.store.finish_pipeline_run(run_one, "complete", outcome="ok")
        run_two = self.store.create_pipeline_run(feature["id"], 2)
        step_two = self.store.create_pipeline_step(run_two, "review",
                                                   "prompt")
        self.store.finish_pipeline_step(run_two, step_two, "failed",
                                        error="boom")
        self.store.finish_pipeline_run(run_two, "failed", outcome="error")
        self.store.record_proposal(feature["id"], run_one, "Follow-up goal",
                                   body="body", rationale="why")
        return feature, run_one, step_one, run_two, step_two

    def test_happy_path_runs_steps_and_proposals(self):
        feature, run_one, step_one, run_two, step_two = self._seed()
        result = feature_pipeline(self.store, feature["id"])
        self.assertIn("2 run(s)", result)
        # Newest first: round 2 before round 1.
        self.assertLess(result.index("round=2"), result.index("round=1"))
        self.assertIn("status=failed", result)
        self.assertIn("outcome=error", result)
        self.assertIn("name='review'", result)
        self.assertIn("tokens=100", result)
        self.assertIn("error=boom", result)
        self.assertIn("title='Follow-up goal'", result)
        self.assertIn("status=proposed", result)

    def test_empty_pipeline_marker(self):
        feature = self._create()
        result = feature_pipeline(self.store, feature["id"])
        self.assertIn("0 run(s)", result)
        self.assertIn("(no pipeline runs)", result)

    def test_unknown_feature_is_error(self):
        result = feature_pipeline(self.store, "nope")
        self.assertTrue(result.startswith("error:"), result)

    def test_missing_feature_id_is_error(self):
        result = feature_pipeline(self.store, "")
        self.assertEqual(result, "error: feature_id is required")

    def test_runs_limit_truncates_with_marker(self):
        feature = self._create()
        for round_number in range(1, 4):
            self.store.create_pipeline_run(feature["id"], round_number)
        result = feature_pipeline(self.store, feature["id"], runs_limit=2)
        self.assertIn("3 run(s), showing 2", result)
        self.assertIn("1 more run(s) not shown", result)
        self.assertNotIn("round=1", result)

    def test_bad_runs_limit_is_error(self):
        feature = self._create()
        self.assertEqual(
            feature_pipeline(self.store, feature["id"], runs_limit=0),
            "error: runs_limit must be at least 1")
        self.assertEqual(
            feature_pipeline(self.store, feature["id"], runs_limit="x"),
            "error: runs_limit must be an integer")


class PipelineEventsTests(FeatureToolTestCase):
    """``pipeline_events``: one step's transcript, paged by seq."""

    def _seed(self):
        feature = self._create()
        run_id = self.store.create_pipeline_run(feature["id"], 1)
        step_id = self.store.create_pipeline_step(run_id, "review",
                                                  "prompt")
        with self.store._board() as conn:
            for index in range(3):
                conn.execute(
                    "INSERT INTO pipeline_events (run_id, step_id, "
                    "iteration, kind, step, payload, created) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (run_id, step_id, index, "message", index,
                     '{"text": "event %d"}' % index, 1000.0 + index))
        return run_id, step_id

    def test_happy_path_returns_events_in_seq_order(self):
        run_id, step_id = self._seed()
        result = pipeline_events(self.store, run_id, step_id)
        self.assertIn("3 matching, showing 3", result)
        self.assertIn("kind=message", result)
        self.assertIn("event 0", result)
        self.assertIn("event 2", result)
        self.assertLess(result.index("event 0"), result.index("event 2"))

    def test_after_pages_by_seq(self):
        run_id, step_id = self._seed()
        result = pipeline_events(self.store, run_id, step_id, after=1)
        self.assertIn("2 matching, showing 2", result)
        self.assertNotIn("event 0", result)

    def test_limit_truncates_with_marker(self):
        run_id, step_id = self._seed()
        result = pipeline_events(self.store, run_id, step_id, limit=2)
        self.assertIn("3 matching, showing 2", result)
        self.assertIn("1 more event(s) not shown", result)

    def test_unknown_run_is_error(self):
        result = pipeline_events(self.store, 999, 1)
        self.assertIn("pipeline run not found", result)

    def test_unknown_step_is_error(self):
        run_id, _step_id = self._seed()
        result = pipeline_events(self.store, run_id, 999)
        self.assertIn("pipeline step not found", result)

    def test_missing_ids_are_errors(self):
        self.assertEqual(pipeline_events(self.store, None, 1),
                         "error: run_id is required")
        self.assertEqual(pipeline_events(self.store, 1, None),
                         "error: step_id is required")
        self.assertEqual(pipeline_events(self.store, -1, 1),
                         "error: run_id must be at least 1")


class RegistryDispatchTests(FeatureToolTestCase):
    """The tools are dispatchable through the chat registry only."""

    def test_all_feature_tools_dispatch_through_chat_registry(self):
        outcome = self.dispatch("feature_create", {"title": "Dispatched"})
        self.assertIn("created feature:", outcome.result)
        feature_id = self.store.list_features()[0]["id"]
        run_id = self.store.create_pipeline_run(feature_id, 1)
        step_id = self.store.create_pipeline_step(run_id, "review",
                                                  "prompt")
        for name, arguments in (
            ("feature_list", {}),
            ("feature_read", {"feature_id": feature_id}),
            ("feature_update", {"feature_id": feature_id, "title": "Renamed"}),
            ("feature_pipeline", {"feature_id": feature_id}),
            ("pipeline_events", {"run_id": run_id, "step_id": step_id}),
            ("feature_delete", {"feature_id": feature_id}),
        ):
            outcome = self.dispatch(name, arguments)
            self.assertFalse(outcome.result.startswith("error:"), name)
            self.assertEqual(outcome.metadata["tool"], name)

    def test_broken_store_degrades_to_error_string(self):
        blocker = self.workspace / "blocker"
        blocker.write_text("not a directory", encoding="utf-8")
        bad_path = os.path.join(str(blocker), "board.db")
        for name, arguments in (
            ("feature_list", {}),
            ("feature_read", {"feature_id": "x"}),
            ("feature_create", {"title": "x"}),
            ("feature_update", {"feature_id": "x"}),
            ("feature_pipeline", {"feature_id": "x"}),
            ("pipeline_events", {"run_id": 1, "step_id": 1}),
            ("feature_delete", {"feature_id": "x"}),
        ):
            outcome = execute_tool(
                name, arguments,
                workspace=self.workspace, shell=self.shell,
                shell_kind=self.kind, timeout=30, max_output=8000,
                board_path=bad_path,
            )
            self.assertTrue(outcome.result.startswith("error:"), name)

    def test_feature_tools_not_dispatchable_in_loop_registry(self):
        for name in FEATURE_TOOL_NAMES:
            outcome = self.dispatch(name, {}, execute=loop_execute_tool)
            self.assertIn("error: unknown tool", outcome.result)


if __name__ == "__main__":
    unittest.main()
