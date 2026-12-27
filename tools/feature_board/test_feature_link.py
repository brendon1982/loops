"""Unit tests for the feature-linking board tool (tools/feature_board/feature_link.py).

Covers listing, adding, removing (specific link and all-of-kind),
deleted-target resolution, cycle and self-link errors, unknown-feature
and missing-argument errors, dispatch through the chat registry, and
proof that the tool is chat-only (never dispatchable in the loop
registry). Mirrors tools/feature_board/test_goal_link.py for the feature namespace.
"""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.feature_board.feature_link import feature_link  # noqa: E402
from tools.support.db_template import (  # noqa: E402
    BoardToolTemplateMixin,
    ShellDetectionMixin,
)
from tools.chat_support.chat_registry import execute_tool  # noqa: E402
from tools.feature_board.loop_registry_v2 import execute_tool as loop_execute_tool  # noqa: E402


def _fid(store, title="Feature"):
    """Create a feature and return its id."""
    return store.create_feature(title)["id"]


class FeatureLinkToolTestCase(BoardToolTemplateMixin, ShellDetectionMixin, unittest.TestCase):
    """Base case: a real BoardStore in a temp workspace."""

    # setUp/tearDown come from the shared template harness
    # (tools/support/db_template.py): one pre-migrated template per class, one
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


class FeatureLinkListTests(FeatureLinkToolTestCase):
    def test_listing_unlinked_feature(self):
        fid = _fid(self.store)
        result = feature_link(self.store, feature_id=fid)
        self.assertIn("no links", result)
        self.assertIn(fid, result)

    def test_listing_shows_kind_and_target_title(self):
        a = _fid(self.store, "Alpha")
        b = _fid(self.store, "Beta")
        self.store.add_feature_link(a, b, "depends_on")
        result = feature_link(self.store, feature_id=a)
        self.assertIn("depends_on", result)
        self.assertIn("Beta", result)
        self.assertIn("out", result)

    def test_listing_shows_incoming_links(self):
        a = _fid(self.store, "Alpha")
        b = _fid(self.store, "Beta")
        self.store.add_feature_link(b, a, "related_to")
        result = feature_link(self.store, feature_id=a)
        self.assertIn("in", result)
        self.assertIn("related_to", result)
        self.assertIn("Beta", result)

    def test_listing_resolves_deleted_target(self):
        # delete_feature removes the feature's link rows, so a dangling
        # row can only appear via raw SQL; the tool must still resolve
        # it to "(deleted)" instead of crashing.
        a = _fid(self.store, "Alpha")
        b = _fid(self.store, "Beta")
        self.store.add_feature_link(a, b, "depends_on")
        with self.store._board() as conn:
            conn.execute("DELETE FROM features WHERE id = ?", (b,))
        result = feature_link(self.store, feature_id=a)
        self.assertIn("(deleted)", result)
        self.assertNotIn("Beta", result)


class FeatureLinkAddTests(FeatureLinkToolTestCase):
    def test_add_link(self):
        a = _fid(self.store, "Alpha")
        b = _fid(self.store, "Beta")
        result = feature_link(self.store, feature_id=a,
                              link_to=b, kind="depends_on")
        self.assertIn("depends_on", result)
        self.assertIn("Beta", result)
        self.assertEqual(len(self.store.links_for_feature(a)), 1)

    def test_add_link_is_idempotent(self):
        a = _fid(self.store, "Alpha")
        b = _fid(self.store, "Beta")
        feature_link(self.store, feature_id=a, link_to=b,
                     kind="related_to")
        result = feature_link(self.store, feature_id=a, link_to=b,
                              kind="related_to")
        self.assertEqual(result.count("related_to"), 1)

    def test_add_link_cycle_is_error(self):
        a = _fid(self.store, "Alpha")
        b = _fid(self.store, "Beta")
        feature_link(self.store, feature_id=a, link_to=b,
                     kind="depends_on")
        result = feature_link(self.store, feature_id=b, link_to=a,
                              kind="depends_on")
        self.assertTrue(result.startswith("error:"))
        self.assertIn("cycle", result)

    def test_add_self_link_is_error(self):
        a = _fid(self.store, "Alpha")
        result = feature_link(self.store, feature_id=a, link_to=a,
                              kind="related_to")
        self.assertTrue(result.startswith("error:"))

    def test_add_link_unknown_target_is_error(self):
        a = _fid(self.store, "Alpha")
        result = feature_link(self.store, feature_id=a,
                              link_to="nope", kind="depends_on")
        self.assertTrue(result.startswith("error:"))


class FeatureLinkRemoveTests(FeatureLinkToolTestCase):
    def test_remove_specific_link(self):
        a = _fid(self.store, "Alpha")
        b = _fid(self.store, "Beta")
        self.store.add_feature_link(a, b, "depends_on")
        self.store.add_feature_link(a, b, "related_to")
        result = feature_link(self.store, feature_id=a, link_to=b,
                              kind="depends_on", remove=True)
        self.assertIn("related_to", result)
        self.assertNotIn("depends_on", result)

    def test_remove_all_of_kind_either_direction(self):
        a = _fid(self.store, "Alpha")
        b = _fid(self.store, "Beta")
        c = _fid(self.store, "Gamma")
        self.store.add_feature_link(a, b, "depends_on")
        self.store.add_feature_link(c, a, "depends_on")
        self.store.add_feature_link(a, b, "related_to")
        result = feature_link(self.store, feature_id=a,
                              kind="depends_on", remove=True)
        self.assertIn("related_to", result)
        self.assertNotIn("depends_on", result)

    def test_remove_unknown_link_is_a_noop(self):
        a = _fid(self.store, "Alpha")
        b = _fid(self.store, "Beta")
        result = feature_link(self.store, feature_id=a, link_to=b,
                              kind="depends_on", remove=True)
        self.assertIn("no links", result)


class FeatureLinkErrorTests(FeatureLinkToolTestCase):
    def test_missing_feature_id_is_error(self):
        result = feature_link(self.store, feature_id="")
        self.assertTrue(result.startswith("error:"))

    def test_unknown_feature_is_error(self):
        result = feature_link(self.store, feature_id="nope")
        self.assertTrue(result.startswith("error:"))

    def test_add_without_link_to_is_error(self):
        a = _fid(self.store, "Alpha")
        result = feature_link(self.store, feature_id=a,
                              kind="depends_on")
        self.assertTrue(result.startswith("error:"))
        self.assertIn("link_to is required", result)

    def test_add_without_kind_is_error(self):
        a = _fid(self.store, "Alpha")
        b = _fid(self.store, "Beta")
        result = feature_link(self.store, feature_id=a, link_to=b)
        self.assertTrue(result.startswith("error:"))
        self.assertIn("kind is required", result)

    def test_invalid_kind_is_error(self):
        a = _fid(self.store, "Alpha")
        b = _fid(self.store, "Beta")
        result = feature_link(self.store, feature_id=a, link_to=b,
                              kind="nope")
        self.assertTrue(result.startswith("error:"))
        self.assertIn("invalid kind", result)

    def test_remove_without_kind_is_error(self):
        a = _fid(self.store, "Alpha")
        result = feature_link(self.store, feature_id=a, remove=True)
        self.assertTrue(result.startswith("error:"))
        self.assertIn("kind is required", result)


class FeatureLinkDispatchTests(FeatureLinkToolTestCase):
    def test_dispatch_through_chat_registry(self):
        a = _fid(self.store, "Alpha")
        b = _fid(self.store, "Beta")
        outcome = self.dispatch("feature_link", {
            "feature_id": a, "link_to": b,
            "kind": "depends_on"})
        self.assertFalse(outcome.result.startswith("error:"))
        self.assertIn("Beta", outcome.result)
        self.assertEqual(outcome.metadata["tool"], "feature_link")
        self.assertEqual(outcome.metadata["board_path"], self.board_path)

    def test_dispatch_listing(self):
        fid = _fid(self.store)
        outcome = self.dispatch("feature_link", {"feature_id": fid})
        self.assertIn("no links", outcome.result)

    def test_dispatch_remove(self):
        a = _fid(self.store, "Alpha")
        b = _fid(self.store, "Beta")
        self.store.add_feature_link(a, b, "related_to")
        outcome = self.dispatch("feature_link", {
            "feature_id": a, "link_to": b,
            "kind": "related_to", "remove": True})
        self.assertIn("no links", outcome.result)

    def test_broken_store_degrades_to_error_string(self):
        blocker = self.workspace / "blocker"
        blocker.write_text("not a directory", encoding="utf-8")
        bad_path = os.path.join(str(blocker), "board.db")
        outcome = execute_tool(
            "feature_link", {"feature_id": "x"},
            workspace=self.workspace, shell=self.shell,
            shell_kind=self.kind, timeout=30, max_output=8000,
            board_path=bad_path,
        )
        self.assertTrue(outcome.result.startswith("error:"))
        self.assertIn("cannot open board database", outcome.result)

    def test_feature_link_not_dispatchable_in_loop_registry(self):
        outcome = self.dispatch("feature_link", {"feature_id": "x"},
                                execute=loop_execute_tool)
        self.assertIn("error: unknown tool", outcome.result)


if __name__ == "__main__":
    unittest.main()
