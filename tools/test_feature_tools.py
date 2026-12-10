"""Unit tests for the five feature tools (tools/feature_tools.py).

Covers each tool's happy path, validation errors (empty title, invalid
status, missing ids, bad limits), unknown-feature errors, and the
registry dispatch — including ``board_create`` with ``feature_id`` and
the loop registry's blindness to feature tools.

Run with:  python -m unittest tools.test_feature_tools -v
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.board_support import get_board_store  # noqa: E402
from tools.chat_registry import execute_tool  # noqa: E402
from tools.feature_tools import (  # noqa: E402
    feature_create,
    feature_delete,
    feature_list,
    feature_read,
    feature_update,
)
from tools.loop_registry import execute_tool as loop_execute_tool  # noqa: E402
from tools.test_tools import detect_test_shell  # noqa: E402

FEATURE_TOOL_NAMES = ("feature_create", "feature_list", "feature_read",
                      "feature_update", "feature_delete")


class FeatureToolTestCase(unittest.TestCase):
    """Base case: a real BoardStore in a temp workspace."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.workspace = Path(self.temp.name)
        self.board_path = os.path.join(str(self.workspace), "data", "board.db")
        self.store = get_board_store(self.board_path, self.workspace)
        self.shell, self.kind = detect_test_shell()

    def tearDown(self):
        self.temp.cleanup()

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
    def test_happy_path_includes_cards_and_history(self):
        feature = self._create("Alpha")
        self.store.create_card("Goal One", feature_id=feature["id"])
        self.store.update_feature(feature["id"], status="running")
        result = feature_read(self.store, feature["id"])
        self.assertIn("feature:", result)
        self.assertIn("Alpha", result)
        self.assertIn("goal cards:", result)
        self.assertIn("Goal One", result)
        self.assertIn("history", result)
        self.assertIn("draft -> running", result)

    def test_no_cards_marker(self):
        feature = self._create("Empty")
        result = feature_read(self.store, feature["id"])
        self.assertIn("(no goal cards)", result)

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


class BoardCreateFeatureTests(FeatureToolTestCase):
    """board_create gained an optional feature_id parameter."""

    def test_card_scoped_to_feature(self):
        feature = self._create("Alpha")
        outcome = self.dispatch("board_create", {
            "title": "Goal One", "feature_id": feature["id"]})
        self.assertIn("created card:", outcome.result)
        cards = self.store.cards_for_feature(feature["id"])
        self.assertEqual(len(cards), 1)
        self.assertEqual(cards[0]["title"], "Goal One")

    def test_unknown_feature_id_is_error(self):
        outcome = self.dispatch("board_create", {
            "title": "Goal One", "feature_id": "0" * 32})
        self.assertTrue(outcome.result.startswith("error:"))


class RegistryDispatchTests(FeatureToolTestCase):
    """The tools are dispatchable through the chat registry only."""

    def test_all_five_dispatch_through_chat_registry(self):
        outcome = self.dispatch("feature_create", {"title": "Dispatched"})
        self.assertIn("created feature:", outcome.result)
        feature_id = self.store.list_features()[0]["id"]
        for name, arguments in (
            ("feature_list", {}),
            ("feature_read", {"feature_id": feature_id}),
            ("feature_update", {"feature_id": feature_id, "title": "Renamed"}),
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
