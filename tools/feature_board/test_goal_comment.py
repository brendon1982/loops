"""Unit tests for the goal-commenting board tool (tools/feature_board/goal_comment.py).

Covers listing, adding (default and explicit author), append-only
behaviour, any-column commenting, unknown-goal and missing-argument
errors, dispatch through the chat registry, the ``goal_read``
comments section, and proof that the tool is chat-only (never
dispatchable in the loop registry).
"""

from ralphman.testing import bootstrap  # noqa: F401
import os
import sys
import unittest
from pathlib import Path

from tools.feature_board.goal_comment import goal_comment  # noqa: E402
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

class CommentToolTestCase(BoardToolTemplateMixin, ShellDetectionMixin, unittest.TestCase):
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

class GoalCommentListTests(CommentToolTestCase):
    def test_listing_uncommented_goal(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        result = goal_comment(self.store, goal_id=goal["id"])
        self.assertIn("no comments", result)
        self.assertIn(goal["id"], result)

    def test_listing_shows_author_text_and_timestamp(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        self.store.add_comment(goal["id"], "user", "decided X")
        result = goal_comment(self.store, goal_id=goal["id"])
        self.assertIn("] user: decided X", result)
        # The timestamp renders as UTC ISO text (year prefix).
        self.assertIn("20", result)

    def test_listing_is_oldest_first(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        self.store.add_comment(goal["id"], "user", "first")
        self.store.add_comment(goal["id"], "user", "second")
        result = goal_comment(self.store, goal_id=goal["id"])
        self.assertLess(result.index("first"), result.index("second"))

class GoalCommentAddTests(CommentToolTestCase):
    def test_add_comment_defaults_to_assistant_author(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        result = goal_comment(self.store, goal_id=goal["id"],
                              add="a caveat")
        self.assertEqual(result, "comment added to goal %s" % goal["id"])
        comments = self.store.comments_for_card(goal["id"])
        self.assertEqual(len(comments), 1)
        self.assertEqual(comments[0]["author"], "assistant")
        self.assertEqual(comments[0]["text"], "a caveat")

    def test_add_comment_with_explicit_author(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        result = goal_comment(self.store, goal_id=goal["id"],
                              add="a decision", author="ralph")
        self.assertEqual(result, "comment added to goal %s" % goal["id"])
        comments = self.store.comments_for_card(goal["id"])
        self.assertEqual(comments[0]["author"], "ralph")
        self.assertEqual(comments[0]["text"], "a decision")

    def test_add_comment_is_append_only(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        goal_comment(self.store, goal_id=goal["id"], add="first")
        result = goal_comment(self.store, goal_id=goal["id"],
                              add="second")
        # The second add is a confirmation, not a re-listing.
        self.assertEqual(result, "comment added to goal %s" % goal["id"])
        self.assertNotIn("first", result)
        self.assertEqual(len(self.store.comments_for_card(goal["id"])), 2)

    def test_add_comment_allowed_on_any_column(self):
        # Unlike edits (backlog-only), comments work in every column.
        goal = self.store.create_card("Alpha", column="done", feature_id=_fid(self.store))
        result = goal_comment(self.store, goal_id=goal["id"],
                              add="context at any time")
        self.assertFalse(result.startswith("error:"))
        self.assertEqual(result,
                         "comment added to goal %s" % goal["id"])

    def test_add_does_not_echo_existing_or_new_comment(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        sentinel = "sentinel " * 100
        self.store.add_comment(goal["id"], "user", sentinel)
        result = goal_comment(self.store, goal_id=goal["id"],
                              add="short note")
        self.assertNotIn(sentinel, result)
        self.assertNotIn("short note", result)
        self.assertEqual(result,
                         "comment added to goal %s" % goal["id"])

    def test_add_blank_comment_is_a_noop_listing(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        result = goal_comment(self.store, goal_id=goal["id"], add="   ")
        self.assertIn("no comments", result)
        self.assertEqual(self.store.comments_for_card(goal["id"]), [])

class GoalCommentErrorTests(CommentToolTestCase):
    def test_missing_goal_id_is_error(self):
        result = goal_comment(self.store, goal_id="")
        self.assertTrue(result.startswith("error:"))

    def test_unknown_goal_is_error(self):
        result = goal_comment(self.store, goal_id="nope")
        self.assertTrue(result.startswith("error:"))

    def test_add_on_unknown_goal_is_error(self):
        result = goal_comment(self.store, goal_id="nope", add="note")
        self.assertTrue(result.startswith("error:"))

class GoalCommentDispatchTests(CommentToolTestCase):
    def test_dispatch_through_chat_registry(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        outcome = self.dispatch("goal_comment", {
            "goal_id": goal["id"], "add": "a note", "author": "ralph"})
        self.assertFalse(outcome.result.startswith("error:"))
        self.assertEqual(outcome.result,
                         "comment added to goal %s" % goal["id"])
        self.assertEqual(outcome.metadata["tool"], "goal_comment")
        self.assertEqual(outcome.metadata["board_path"], self.board_path)

    def test_dispatch_listing(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        outcome = self.dispatch("goal_comment", {"goal_id": goal["id"]})
        self.assertIn("no comments", outcome.result)

    def test_broken_store_degrades_to_error_string(self):
        blocker = self.workspace / "blocker"
        blocker.write_text("not a directory", encoding="utf-8")
        bad_path = os.path.join(str(blocker), "board.db")
        outcome = execute_tool(
            "goal_comment", {"goal_id": "x"},
            workspace=self.workspace, shell=self.shell,
            shell_kind=self.kind, timeout=30, max_output=8000,
            board_path=bad_path,
        )
        self.assertTrue(outcome.result.startswith("error:"))
        self.assertIn("cannot open board database", outcome.result)

    def test_goal_comment_not_dispatchable_in_loop_registry(self):
        outcome = self.dispatch("goal_comment", {"goal_id": "x"},
                                execute=loop_execute_tool)
        self.assertIn("error: unknown tool", outcome.result)

class GoalReadCommentsTests(CommentToolTestCase):
    def test_goal_read_shows_comments_section(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        self.store.add_comment(goal["id"], "user", "decided X")
        result = goal_read(self.store, goal_id=goal["id"])
        self.assertIn("comments:", result)
        self.assertIn("] user: decided X", result)

    def test_goal_read_shows_no_comments(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        result = goal_read(self.store, goal_id=goal["id"])
        self.assertIn("comments:", result)
        self.assertIn("(no comments)", result)

if __name__ == "__main__":
    unittest.main()
