"""Unit tests for the feature re-run tool (tools/feature_rerun_tools.py).

Covers the status refusals (a non-stranded status), the
missing/unknown feature errors, and the registry dispatch — including
the loop registry's blindness to the tool.

The happy-path and in-flight-refusal cases were removed together with
the pipeline execution engine: the tool's whole scenario was publishing
the ``feature.reviewable`` handoff row that the (now deleted) pipeline
consumer re-queued, and that topic no longer exists in ``events_log``.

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


class FeatureRerunToolTestCase(BoardToolTemplateMixin,
                               ShellDetectionMixin, unittest.TestCase):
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


class FeatureRerunRefusalTests(FeatureRerunToolTestCase):
    def test_draft_status_is_refused(self):
        feature = self._create("Draft")
        result = feature_rerun_pipeline(self.store, feature["id"])
        self.assertTrue(result.startswith("error:"), result)
        self.assertIn("reviewing", result)

    def test_complete_status_is_refused(self):
        feature = self._create("Done", status="complete")
        result = feature_rerun_pipeline(self.store, feature["id"])
        self.assertTrue(result.startswith("error:"), result)

    def test_running_status_is_refused(self):
        feature = self._create("Running", status="running")
        result = feature_rerun_pipeline(self.store, feature["id"])
        self.assertTrue(result.startswith("error:"), result)

    def test_missing_feature_id_is_error(self):
        self.assertEqual(feature_rerun_pipeline(self.store, ""),
                         "error: feature_id is required")

    def test_unknown_feature_is_error(self):
        result = feature_rerun_pipeline(self.store, "0" * 32)
        self.assertTrue(result.startswith("error:"), result)


class FeatureRerunRegistryTests(FeatureRerunToolTestCase):
    """The tool is dispatchable through the chat registry only."""

    def test_dispatch_through_chat_registry(self):
        outcome = self.dispatch("feature_rerun_pipeline",
                                {"feature_id": ""})
        self.assertTrue(outcome.result.startswith("error:"),
                         outcome.result)
        self.assertEqual(outcome.metadata["tool"], "feature_rerun_pipeline")

    def test_not_dispatchable_in_loop_registry(self):
        outcome = self.dispatch("feature_rerun_pipeline", {},
                                execute=loop_execute_tool)
        self.assertIn("error: unknown tool", outcome.result)


if __name__ == "__main__":
    unittest.main()
