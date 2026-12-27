"""Unit tests for the goal-linking board tool (tools/feature_board/goal_link.py).

Covers listing, adding, removing (specific link and all-of-kind),
deleted-target resolution, cycle and self-link errors, unknown-goal and
missing-argument errors, dispatch through the chat registry, the
``goal_read`` links section, and proof that the tool is chat-only
(never dispatchable in the loop registry).
"""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.feature_board.goal_link import goal_link  # noqa: E402
from tools.support.db_template import (  # noqa: E402
    BoardToolTemplateMixin,
    ShellDetectionMixin,
)
from tools.feature_board.goal_tools import goal_read  # noqa: E402
from tools.chat_support.chat_registry import execute_tool  # noqa: E402
from tools.feature_board.loop_registry_v2 import execute_tool as loop_execute_tool  # noqa: E402


def _fid(store):
    """Create a feature and return its id (every card needs a parent)."""
    return store.create_feature("Feature")["id"]



class LinkToolTestCase(BoardToolTemplateMixin, ShellDetectionMixin, unittest.TestCase):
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


class GoalLinkListTests(LinkToolTestCase):
    def test_listing_unlinked_goal(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        result = goal_link(self.store, goal_id=goal["id"])
        self.assertIn("no links", result)
        self.assertIn(goal["id"], result)

    def test_listing_shows_kind_and_target_title(self):
        a = self.store.create_card("Alpha", feature_id=_fid(self.store))
        b = self.store.create_card("Beta", feature_id=_fid(self.store))
        self.store.add_link(a["id"], b["id"], "depends_on")
        result = goal_link(self.store, goal_id=a["id"])
        self.assertIn("depends_on", result)
        self.assertIn("Beta", result)
        self.assertIn("out", result)

    def test_listing_shows_incoming_links(self):
        a = self.store.create_card("Alpha", feature_id=_fid(self.store))
        b = self.store.create_card("Beta", feature_id=_fid(self.store))
        self.store.add_link(b["id"], a["id"], "related_to")
        result = goal_link(self.store, goal_id=a["id"])
        self.assertIn("in", result)
        self.assertIn("related_to", result)
        self.assertIn("Beta", result)

    def test_listing_resolves_deleted_target(self):
        # delete_card removes the goal's link rows, so a dangling row
        # can only appear via raw SQL; the tool must still resolve it
        # to "(deleted)" instead of crashing.
        a = self.store.create_card("Alpha", feature_id=_fid(self.store))
        b = self.store.create_card("Beta", feature_id=_fid(self.store))
        self.store.add_link(a["id"], b["id"], "depends_on")
        self.store.delete_card(b["id"])
        result = goal_link(self.store, goal_id=a["id"])
        self.assertIn("no links", result)
        with self.store._board() as conn:
            conn.execute(
                "INSERT INTO card_links (from_id, to_id, kind, created) "
                "VALUES (?, ?, 'depends_on', 0)", (a["id"], b["id"]))
        result = goal_link(self.store, goal_id=a["id"])
        self.assertIn("(deleted)", result)
        self.assertNotIn("Beta", result)


class GoalLinkAddTests(LinkToolTestCase):
    def test_add_link(self):
        a = self.store.create_card("Alpha", feature_id=_fid(self.store))
        b = self.store.create_card("Beta", feature_id=_fid(self.store))
        result = goal_link(self.store, goal_id=a["id"],
                           link_to=b["id"], kind="depends_on")
        self.assertIn("depends_on", result)
        self.assertIn("Beta", result)
        self.assertEqual(len(self.store.links_for_card(a["id"])), 1)

    def test_add_link_is_idempotent(self):
        a = self.store.create_card("Alpha", feature_id=_fid(self.store))
        b = self.store.create_card("Beta", feature_id=_fid(self.store))
        goal_link(self.store, goal_id=a["id"], link_to=b["id"],
                  kind="related_to")
        result = goal_link(self.store, goal_id=a["id"],
                           link_to=b["id"], kind="related_to")
        self.assertEqual(result.count("related_to"), 1)

    def test_add_link_cycle_is_error(self):
        a = self.store.create_card("Alpha", feature_id=_fid(self.store))
        b = self.store.create_card("Beta", feature_id=_fid(self.store))
        goal_link(self.store, goal_id=a["id"], link_to=b["id"],
                  kind="depends_on")
        result = goal_link(self.store, goal_id=b["id"],
                           link_to=a["id"], kind="depends_on")
        self.assertTrue(result.startswith("error:"))
        self.assertIn("cycle", result)

    def test_add_self_link_is_error(self):
        a = self.store.create_card("Alpha", feature_id=_fid(self.store))
        result = goal_link(self.store, goal_id=a["id"],
                           link_to=a["id"], kind="related_to")
        self.assertTrue(result.startswith("error:"))

    def test_add_link_unknown_target_is_error(self):
        a = self.store.create_card("Alpha", feature_id=_fid(self.store))
        result = goal_link(self.store, goal_id=a["id"],
                           link_to="nope", kind="depends_on")
        self.assertTrue(result.startswith("error:"))


class GoalLinkRemoveTests(LinkToolTestCase):
    def test_remove_specific_link(self):
        a = self.store.create_card("Alpha", feature_id=_fid(self.store))
        b = self.store.create_card("Beta", feature_id=_fid(self.store))
        self.store.add_link(a["id"], b["id"], "depends_on")
        self.store.add_link(a["id"], b["id"], "related_to")
        result = goal_link(self.store, goal_id=a["id"],
                           link_to=b["id"], kind="depends_on",
                           remove=True)
        self.assertIn("related_to", result)
        self.assertNotIn("depends_on", result)

    def test_remove_all_of_kind_either_direction(self):
        a = self.store.create_card("Alpha", feature_id=_fid(self.store))
        b = self.store.create_card("Beta", feature_id=_fid(self.store))
        c = self.store.create_card("Gamma", feature_id=_fid(self.store))
        self.store.add_link(a["id"], b["id"], "depends_on")
        self.store.add_link(c["id"], a["id"], "depends_on")
        self.store.add_link(a["id"], b["id"], "related_to")
        result = goal_link(self.store, goal_id=a["id"],
                           kind="depends_on", remove=True)
        self.assertIn("related_to", result)
        self.assertNotIn("depends_on", result)

    def test_remove_unknown_link_is_a_noop(self):
        a = self.store.create_card("Alpha", feature_id=_fid(self.store))
        b = self.store.create_card("Beta", feature_id=_fid(self.store))
        result = goal_link(self.store, goal_id=a["id"],
                           link_to=b["id"], kind="depends_on",
                           remove=True)
        self.assertIn("no links", result)


class GoalLinkErrorTests(LinkToolTestCase):
    def test_missing_goal_id_is_error(self):
        result = goal_link(self.store, goal_id="")
        self.assertTrue(result.startswith("error:"))

    def test_unknown_goal_is_error(self):
        result = goal_link(self.store, goal_id="nope")
        self.assertTrue(result.startswith("error:"))

    def test_add_without_link_to_is_error(self):
        a = self.store.create_card("Alpha", feature_id=_fid(self.store))
        result = goal_link(self.store, goal_id=a["id"],
                           kind="depends_on")
        self.assertTrue(result.startswith("error:"))
        self.assertIn("link_to is required", result)

    def test_add_without_kind_is_error(self):
        a = self.store.create_card("Alpha", feature_id=_fid(self.store))
        b = self.store.create_card("Beta", feature_id=_fid(self.store))
        result = goal_link(self.store, goal_id=a["id"],
                           link_to=b["id"])
        self.assertTrue(result.startswith("error:"))
        self.assertIn("kind is required", result)

    def test_invalid_kind_is_error(self):
        a = self.store.create_card("Alpha", feature_id=_fid(self.store))
        b = self.store.create_card("Beta", feature_id=_fid(self.store))
        result = goal_link(self.store, goal_id=a["id"],
                           link_to=b["id"], kind="nope")
        self.assertTrue(result.startswith("error:"))
        self.assertIn("invalid kind", result)

    def test_remove_without_kind_is_error(self):
        a = self.store.create_card("Alpha", feature_id=_fid(self.store))
        result = goal_link(self.store, goal_id=a["id"], remove=True)
        self.assertTrue(result.startswith("error:"))
        self.assertIn("kind is required", result)


class GoalLinkDispatchTests(LinkToolTestCase):
    def test_dispatch_through_chat_registry(self):
        a = self.store.create_card("Alpha", feature_id=_fid(self.store))
        b = self.store.create_card("Beta", feature_id=_fid(self.store))
        outcome = self.dispatch("goal_link", {
            "goal_id": a["id"], "link_to": b["id"],
            "kind": "depends_on"})
        self.assertFalse(outcome.result.startswith("error:"))
        self.assertIn("Beta", outcome.result)
        self.assertEqual(outcome.metadata["tool"], "goal_link")
        self.assertEqual(outcome.metadata["board_path"], self.board_path)

    def test_dispatch_listing(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        outcome = self.dispatch("goal_link", {"goal_id": goal["id"]})
        self.assertIn("no links", outcome.result)

    def test_dispatch_remove(self):
        a = self.store.create_card("Alpha", feature_id=_fid(self.store))
        b = self.store.create_card("Beta", feature_id=_fid(self.store))
        self.store.add_link(a["id"], b["id"], "related_to")
        outcome = self.dispatch("goal_link", {
            "goal_id": a["id"], "link_to": b["id"],
            "kind": "related_to", "remove": True})
        self.assertIn("no links", outcome.result)

    def test_broken_store_degrades_to_error_string(self):
        blocker = self.workspace / "blocker"
        blocker.write_text("not a directory", encoding="utf-8")
        bad_path = os.path.join(str(blocker), "board.db")
        outcome = execute_tool(
            "goal_link", {"goal_id": "x"},
            workspace=self.workspace, shell=self.shell,
            shell_kind=self.kind, timeout=30, max_output=8000,
            board_path=bad_path,
        )
        self.assertTrue(outcome.result.startswith("error:"))
        self.assertIn("cannot open board database", outcome.result)

    def test_goal_link_not_dispatchable_in_loop_registry(self):
        outcome = self.dispatch("goal_link", {"goal_id": "x"},
                                execute=loop_execute_tool)
        self.assertIn("error: unknown tool", outcome.result)


class GoalReadLinksTests(LinkToolTestCase):
    def test_goal_read_shows_links_section(self):
        a = self.store.create_card("Alpha", feature_id=_fid(self.store))
        b = self.store.create_card("Beta", feature_id=_fid(self.store))
        self.store.add_link(a["id"], b["id"], "depends_on")
        result = goal_read(self.store, goal_id=a["id"])
        self.assertIn("links:", result)
        self.assertIn("depends_on", result)
        self.assertIn("Beta", result)

    def test_goal_read_shows_no_links(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        result = goal_read(self.store, goal_id=goal["id"])
        self.assertIn("links:", result)
        self.assertIn("(no links)", result)

    def test_goal_read_links_show_deleted_target(self):
        # delete_card cleans up link rows; a dangling row (raw SQL)
        # must render as "(deleted)".
        a = self.store.create_card("Alpha", feature_id=_fid(self.store))
        b = self.store.create_card("Beta", feature_id=_fid(self.store))
        self.store.add_link(a["id"], b["id"], "depends_on")
        self.store.delete_card(b["id"])
        result = goal_read(self.store, goal_id=a["id"])
        self.assertIn("(no links)", result)
        with self.store._board() as conn:
            conn.execute(
                "INSERT INTO card_links (from_id, to_id, kind, created) "
                "VALUES (?, ?, 'depends_on', 0)", (a["id"], b["id"]))
        result = goal_read(self.store, goal_id=a["id"])
        self.assertIn("(deleted)", result)


class GoalReadBlockedByTests(LinkToolTestCase):
    def test_goal_read_blocked_by_lists_unmet_dependency_titles(self):
        dep = self.store.create_card("Dependency", column="todo", feature_id=_fid(self.store))
        dependent = self.store.create_card("Dependent", column="todo", feature_id=_fid(self.store))
        self.store.add_link(dependent["id"], dep["id"], "depends_on")
        result = goal_read(self.store, goal_id=dependent["id"])
        self.assertIn("blocked_by: Dependency", result)

    def test_goal_read_blocked_by_empty_when_eligible(self):
        dep = self.store.create_card("Dependency", column="todo", feature_id=_fid(self.store))
        dependent = self.store.create_card("Dependent", column="todo", feature_id=_fid(self.store))
        self.store.add_link(dependent["id"], dep["id"], "depends_on")
        self.store.move_card(dep["id"], "done", reason="user")
        result = goal_read(self.store, goal_id=dependent["id"])
        self.assertIn("blocked_by: \n", result + "\n")

    def test_goal_read_blocked_by_empty_for_non_todo_goals(self):
        dep = self.store.create_card("Dependency", column="backlog",
                                     feature_id=_fid(self.store))
        dependent = self.store.create_card("Dependent", column="backlog",
                                           feature_id=_fid(self.store))
        self.store.add_link(dependent["id"], dep["id"], "depends_on")
        result = goal_read(self.store, goal_id=dependent["id"])
        self.assertIn("blocked_by: \n", result + "\n")

    def test_goal_read_blocked_by_shows_deleted_dependency(self):
        dep = self.store.create_card("Dependency", column="todo", feature_id=_fid(self.store))
        dependent = self.store.create_card("Dependent", column="todo", feature_id=_fid(self.store))
        self.store.add_link(dependent["id"], dep["id"], "depends_on")
        with self.store._board() as conn:
            conn.execute("DELETE FROM cards WHERE id = ?", (dep["id"],))
        result = goal_read(self.store, goal_id=dependent["id"])
        self.assertIn("blocked_by: (deleted)", result)


if __name__ == "__main__":
    unittest.main()
