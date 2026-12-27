"""Unit tests for the goal-tagging board tool (tools/feature_board/goal_tag.py).

Covers listing, adding, removing, comma-separated multi-name handling,
normalisation, unknown-goal and missing-goal_id errors, dispatch
through the chat registry, the ``goal_list`` tag filter, and proof
that the tool is chat-only (never dispatchable in the loop registry).
"""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.support.db_template import (  # noqa: E402
    BoardToolTemplateMixin,
    ShellDetectionMixin,
)
from tools.feature_board.goal_tag import goal_tag  # noqa: E402
from tools.feature_board.goal_tools import goal_list  # noqa: E402
from tools.chat_support.chat_registry import execute_tool  # noqa: E402
from tools.feature_board.loop_registry_v2 import execute_tool as loop_execute_tool  # noqa: E402


def _fid(store):
    """Create a feature and return its id (every card needs a parent)."""
    return store.create_feature("Feature")["id"]



class TagToolTestCase(BoardToolTemplateMixin, ShellDetectionMixin, unittest.TestCase):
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


class GoalTagListTests(TagToolTestCase):
    def test_listing_untagged_goal(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        result = goal_tag(self.store, goal_id=goal["id"])
        self.assertIn("no tags", result)
        self.assertIn(goal["id"], result)

    def test_listing_shows_current_tags(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        self.store.add_tags(goal["id"], ["urgent", "bug"])
        result = goal_tag(self.store, goal_id=goal["id"])
        self.assertIn("bug, urgent", result)


class GoalTagAddTests(TagToolTestCase):
    def test_add_single_tag(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        result = goal_tag(self.store, goal_id=goal["id"], add="urgent")
        self.assertIn("urgent", result)
        self.assertEqual(self.store.tags_for_card(goal["id"]), ["urgent"])

    def test_add_comma_separated_tags(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        result = goal_tag(self.store, goal_id=goal["id"],
                          add="urgent, bug , nice-to-have")
        self.assertIn("bug", result)
        self.assertIn("nice-to-have", result)
        self.assertEqual(self.store.tags_for_card(goal["id"]),
                         ["bug", "nice-to-have", "urgent"])

    def test_add_normalises_names(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        result = goal_tag(self.store, goal_id=goal["id"], add="  URGENT ")
        self.assertIn("urgent", result)
        self.assertNotIn("URGENT", result)

    def test_add_is_idempotent(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        goal_tag(self.store, goal_id=goal["id"], add="urgent")
        result = goal_tag(self.store, goal_id=goal["id"], add="urgent")
        self.assertEqual(result, "goal %s tags: urgent" % goal["id"])


class GoalTagRemoveTests(TagToolTestCase):
    def test_remove_tag(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        self.store.add_tags(goal["id"], ["urgent", "bug"])
        result = goal_tag(self.store, goal_id=goal["id"], remove="urgent")
        self.assertIn("bug", result)
        self.assertNotIn("urgent", result)

    def test_remove_comma_separated_tags(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        self.store.add_tags(goal["id"], ["urgent", "bug", "nice"])
        result = goal_tag(self.store, goal_id=goal["id"],
                          remove="urgent, bug")
        self.assertIn("nice", result)
        self.assertNotIn("urgent", result)

    def test_remove_leaves_no_tags(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        self.store.add_tags(goal["id"], ["urgent"])
        result = goal_tag(self.store, goal_id=goal["id"], remove="urgent")
        self.assertIn("no tags", result)

    def test_remove_unknown_tag_is_a_noop(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        self.store.add_tags(goal["id"], ["urgent"])
        result = goal_tag(self.store, goal_id=goal["id"], remove="nope")
        self.assertIn("urgent", result)


class GoalTagErrorTests(TagToolTestCase):
    def test_missing_goal_id_is_error(self):
        result = goal_tag(self.store, goal_id="")
        self.assertTrue(result.startswith("error:"))

    def test_unknown_goal_is_error(self):
        result = goal_tag(self.store, goal_id="nope", add="urgent")
        self.assertTrue(result.startswith("error:"))

    def test_add_and_remove_apply_in_order(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        result = goal_tag(self.store, goal_id=goal["id"],
                          add="urgent, bug", remove="bug")
        self.assertIn("urgent", result)
        self.assertNotIn("bug", result)


class GoalTagDispatchTests(TagToolTestCase):
    def test_dispatch_through_chat_registry(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        outcome = self.dispatch("goal_tag",
                                {"goal_id": goal["id"], "add": "urgent"})
        self.assertFalse(outcome.result.startswith("error:"))
        self.assertEqual(outcome.metadata["tool"], "goal_tag")
        self.assertEqual(outcome.metadata["board_path"], self.board_path)

    def test_dispatch_listing(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        outcome = self.dispatch("goal_tag", {"goal_id": goal["id"]})
        self.assertIn("no tags", outcome.result)

    def test_broken_store_degrades_to_error_string(self):
        blocker = self.workspace / "blocker"
        blocker.write_text("not a directory", encoding="utf-8")
        bad_path = os.path.join(str(blocker), "board.db")
        outcome = execute_tool(
            "goal_tag", {"goal_id": "x"},
            workspace=self.workspace, shell=self.shell,
            shell_kind=self.kind, timeout=30, max_output=8000,
            board_path=bad_path,
        )
        self.assertTrue(outcome.result.startswith("error:"))
        self.assertIn("cannot open board database", outcome.result)

    def test_goal_tag_not_dispatchable_in_loop_registry(self):
        outcome = self.dispatch("goal_tag", {"goal_id": "x"},
                                execute=loop_execute_tool)
        self.assertIn("error: unknown tool", outcome.result)


class GoalListTagFilterTests(TagToolTestCase):
    def test_tag_filter_limits_the_listing(self):
        a = self.store.create_card("Alpha", feature_id=_fid(self.store))
        b = self.store.create_card("Beta", feature_id=_fid(self.store))
        self.store.add_tags(a["id"], ["urgent"])
        result = goal_list(self.store, tag="urgent")
        self.assertIn(a["id"], result)
        self.assertNotIn(b["id"], result)

    def test_tag_filter_normalises_the_name(self):
        a = self.store.create_card("Alpha", feature_id=_fid(self.store))
        self.store.add_tags(a["id"], ["urgent"])
        result = goal_list(self.store, tag=" URGENT ")
        self.assertIn(a["id"], result)

    def test_tag_filter_with_unknown_tag_is_empty(self):
        self.store.create_card("Alpha", feature_id=_fid(self.store))
        result = goal_list(self.store, tag="nope")
        self.assertNotIn("Alpha", result)
        for column in ("backlog", "todo", "wip", "done", "failed"):
            self.assertIn("%s (0):" % column, result)

    def test_tag_filter_combines_with_column(self):
        a = self.store.create_card("Alpha", column="todo", feature_id=_fid(self.store))
        b = self.store.create_card("Beta", feature_id=_fid(self.store))
        self.store.add_tags(a["id"], ["urgent"])
        self.store.add_tags(b["id"], ["urgent"])
        result = goal_list(self.store, column="todo", tag="urgent")
        self.assertIn(a["id"], result)
        self.assertNotIn(b["id"], result)

    def test_tag_filter_dispatches_through_registry(self):
        a = self.store.create_card("Alpha", feature_id=_fid(self.store))
        self.store.add_tags(a["id"], ["urgent"])
        outcome = self.dispatch("goal_list", {"tag": "urgent"})
        self.assertIn(a["id"], outcome.result)


if __name__ == "__main__":
    unittest.main()
