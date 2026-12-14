"""Unit tests for the feature re-run tool (tools/feature_rerun_tools.py).

Covers the happy path (a stranded ``reviewing`` feature gets the
``feature.reviewable`` handoff row in the durable log, the recovery
flag clears, the ``[attention]`` note is stripped), the refusals (a
pipeline run already in flight, a non-stranded status), the
recovery-flagged ``attention`` acceptance, the missing/unknown feature
errors, and the registry dispatch — including the loop registry's
blindness to the tool.

The durable-log assertions use the ``events_log.set_default_log`` test
seam with a throwaway database (the ``test_events_contract.py``
pattern), pointed at this test's board db so the published row lands
where the assertions read it.

Run with:  python -m unittest tools.test_feature_rerun_tools -v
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
from tools.feature_rerun_tools import (  # noqa: E402
    feature_rerun_pipeline,
)
from tools.loop_registry_v2 import execute_tool as loop_execute_tool  # noqa: E402

try:
    from ralphman import events_log
except ImportError:  # running with ralphman/ itself on sys.path (server)
    import events_log


class FeatureRerunToolTestCase(BoardToolTemplateMixin,
                               ShellDetectionMixin, unittest.TestCase):
    """Base case: a real BoardStore in a temp workspace."""

    # setUp/tearDown come from the shared template harness
    # (tools/db_template.py): one pre-migrated template per class, one
    # copy per test; shell/kind are detected once per class.

    def setUp(self):
        super().setUp()
        # Point the durable event log at this test's board db so the
        # tool's publish writes a durable row into the throwaway
        # database instead of the real data/board.db.
        self.log = events_log.EventLog(self.board_path, journal_mode="OFF")
        events_log.set_default_log(self.log)
        self.addCleanup(events_log.set_default_log, None)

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

    def _reviewable_rows(self):
        return self.log.read_events(
            "rerun-tester", channel=events_log.FEATURE_REVIEWABLE_TOPIC)

    def _seed_failed_run(self, feature_id):
        """One failed pipeline run (the stranded-feature shape)."""
        run_id = self.store.create_pipeline_run(feature_id, 1)
        self.store.finish_pipeline_run(run_id, "failed", outcome="error")
        return run_id


class FeatureRerunHappyPathTests(FeatureRerunToolTestCase):
    def test_stranded_reviewing_feature_is_requeued(self):
        feature = self._create("Stranded", status="reviewing")
        self._seed_failed_run(feature["id"])
        result = feature_rerun_pipeline(self.store, feature["id"])
        self.assertFalse(result.startswith("error:"), result)
        self.assertIn(feature["id"], result)
        self.assertIn("re-run queued", result)
        self.assertIn("pipeline consumer", result)
        # The handoff row landed in the durable log.
        rows = self._reviewable_rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["type"], "feature.reviewable")
        self.assertEqual(rows[0]["payload"]["featureId"], feature["id"])
        # No cards: cardId is None.
        self.assertIsNone(rows[0]["payload"]["cardId"])

    def test_card_id_is_the_first_card(self):
        feature = self._create("WithCards", status="reviewing")
        card = self.store.create_card("Goal One", feature_id=feature["id"])
        self._seed_failed_run(feature["id"])
        result = feature_rerun_pipeline(self.store, feature["id"])
        self.assertFalse(result.startswith("error:"), result)
        rows = self._reviewable_rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["payload"]["cardId"], card["id"])

    def test_recovery_flag_and_attention_note_are_cleared(self):
        feature = self._create("Flagged", status="reviewing")
        self.store.update_feature(feature["id"], needs_attention=1,
                                  description="Body text\n\n"
                                  "[attention] recovery: stale run")
        self._seed_failed_run(feature["id"])
        result = feature_rerun_pipeline(self.store, feature["id"])
        self.assertFalse(result.startswith("error:"), result)
        updated = self.store.get_feature(feature["id"])
        self.assertFalse(updated["needs_attention"])
        self.assertEqual(updated["description"], "Body text")

    def test_attention_status_with_recovery_flag_is_accepted(self):
        feature = self._create("Recovered", status="attention")
        self.store.update_feature(feature["id"], needs_attention=1,
                                  description="Body\n\n"
                                  "[attention] recovery: stale run")
        self._seed_failed_run(feature["id"])
        result = feature_rerun_pipeline(self.store, feature["id"])
        self.assertFalse(result.startswith("error:"), result)
        self.assertEqual(len(self._reviewable_rows()), 1)
        updated = self.store.get_feature(feature["id"])
        self.assertFalse(updated["needs_attention"])
        self.assertEqual(updated["description"], "Body")


class FeatureRerunRefusalTests(FeatureRerunToolTestCase):
    def test_in_flight_run_is_refused(self):
        feature = self._create("Busy", status="reviewing")
        run_id = self.store.create_pipeline_run(feature["id"], 1)
        result = feature_rerun_pipeline(self.store, feature["id"])
        self.assertTrue(result.startswith("error:"), result)
        self.assertIn(str(run_id), result)
        self.assertIn("in flight", result)
        self.assertEqual(self._reviewable_rows(), [])

    def test_draft_status_is_refused(self):
        feature = self._create("Draft")
        result = feature_rerun_pipeline(self.store, feature["id"])
        self.assertTrue(result.startswith("error:"), result)
        self.assertIn("reviewing", result)
        self.assertEqual(self._reviewable_rows(), [])

    def test_complete_status_is_refused(self):
        feature = self._create("Done", status="complete")
        result = feature_rerun_pipeline(self.store, feature["id"])
        self.assertTrue(result.startswith("error:"), result)
        self.assertEqual(self._reviewable_rows(), [])

    def test_running_status_is_refused(self):
        feature = self._create("Running", status="running")
        result = feature_rerun_pipeline(self.store, feature["id"])
        self.assertTrue(result.startswith("error:"), result)
        self.assertEqual(self._reviewable_rows(), [])

    def test_missing_feature_id_is_error(self):
        self.assertEqual(feature_rerun_pipeline(self.store, ""),
                         "error: feature_id is required")

    def test_unknown_feature_is_error(self):
        result = feature_rerun_pipeline(self.store, "0" * 32)
        self.assertTrue(result.startswith("error:"), result)


class FeatureRerunRegistryTests(FeatureRerunToolTestCase):
    """The tool is dispatchable through the chat registry only."""

    def test_dispatch_through_chat_registry(self):
        feature = self._create("Dispatched", status="reviewing")
        self._seed_failed_run(feature["id"])
        outcome = self.dispatch("feature_rerun_pipeline",
                                {"feature_id": feature["id"]})
        self.assertFalse(outcome.result.startswith("error:"),
                         outcome.result)
        self.assertEqual(outcome.metadata["tool"], "feature_rerun_pipeline")
        self.assertEqual(len(self._reviewable_rows()), 1)

    def test_not_dispatchable_in_loop_registry(self):
        outcome = self.dispatch("feature_rerun_pipeline", {},
                                execute=loop_execute_tool)
        self.assertIn("error: unknown tool", outcome.result)


if __name__ == "__main__":
    unittest.main()
