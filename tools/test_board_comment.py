"""Unit tests for the card-commenting board tool (tools/board_comment.py).

Covers listing, adding (default and explicit author), append-only
behaviour, any-column commenting, unknown-card and missing-argument
errors, dispatch through the chat registry, the ``board_read``
comments section, and proof that the tool is chat-only (never
dispatchable in the loop registry).
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.board_comment import board_comment  # noqa: E402
from tools.board_support import get_board_store  # noqa: E402
from tools.board_tools import board_read  # noqa: E402
from tools.chat_registry import execute_tool  # noqa: E402
from tools.loop_registry import execute_tool as loop_execute_tool  # noqa: E402
from tools.test_tools import detect_test_shell  # noqa: E402


class CommentToolTestCase(unittest.TestCase):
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


class BoardCommentListTests(CommentToolTestCase):
    def test_listing_uncommented_card(self):
        card = self.store.create_card("Alpha")
        result = board_comment(self.store, card_id=card["id"])
        self.assertIn("no comments", result)
        self.assertIn(card["id"], result)

    def test_listing_shows_author_text_and_timestamp(self):
        card = self.store.create_card("Alpha")
        self.store.add_comment(card["id"], "user", "decided X")
        result = board_comment(self.store, card_id=card["id"])
        self.assertIn("] user: decided X", result)
        # The timestamp renders as UTC ISO text (year prefix).
        self.assertIn("20", result)

    def test_listing_is_oldest_first(self):
        card = self.store.create_card("Alpha")
        self.store.add_comment(card["id"], "user", "first")
        self.store.add_comment(card["id"], "user", "second")
        result = board_comment(self.store, card_id=card["id"])
        self.assertLess(result.index("first"), result.index("second"))


class BoardCommentAddTests(CommentToolTestCase):
    def test_add_comment_defaults_to_assistant_author(self):
        card = self.store.create_card("Alpha")
        result = board_comment(self.store, card_id=card["id"],
                               add="a caveat")
        self.assertIn("] assistant: a caveat", result)
        self.assertIn("a caveat", result)
        comments = self.store.comments_for_card(card["id"])
        self.assertEqual(len(comments), 1)
        self.assertEqual(comments[0]["author"], "assistant")

    def test_add_comment_with_explicit_author(self):
        card = self.store.create_card("Alpha")
        result = board_comment(self.store, card_id=card["id"],
                               add="a decision", author="ralph")
        self.assertIn("] ralph: a decision", result)
        self.assertIn("a decision", result)

    def test_add_comment_is_append_only(self):
        card = self.store.create_card("Alpha")
        board_comment(self.store, card_id=card["id"], add="first")
        result = board_comment(self.store, card_id=card["id"],
                               add="second")
        self.assertIn("first", result)
        self.assertIn("second", result)
        self.assertEqual(len(self.store.comments_for_card(card["id"])), 2)

    def test_add_comment_allowed_on_any_column(self):
        # Unlike edits (backlog-only), comments work in every column.
        card = self.store.create_card("Alpha", column="done")
        result = board_comment(self.store, card_id=card["id"],
                               add="context at any time")
        self.assertFalse(result.startswith("error:"))
        self.assertIn("context at any time", result)

    def test_add_blank_comment_is_a_noop_listing(self):
        card = self.store.create_card("Alpha")
        result = board_comment(self.store, card_id=card["id"], add="   ")
        self.assertIn("no comments", result)
        self.assertEqual(self.store.comments_for_card(card["id"]), [])


class BoardCommentErrorTests(CommentToolTestCase):
    def test_missing_card_id_is_error(self):
        result = board_comment(self.store, card_id="")
        self.assertTrue(result.startswith("error:"))

    def test_unknown_card_is_error(self):
        result = board_comment(self.store, card_id="nope")
        self.assertTrue(result.startswith("error:"))

    def test_add_on_unknown_card_is_error(self):
        result = board_comment(self.store, card_id="nope", add="note")
        self.assertTrue(result.startswith("error:"))


class BoardCommentDispatchTests(CommentToolTestCase):
    def test_dispatch_through_chat_registry(self):
        card = self.store.create_card("Alpha")
        outcome = self.dispatch("board_comment", {
            "card_id": card["id"], "add": "a note", "author": "ralph"})
        self.assertFalse(outcome.result.startswith("error:"))
        self.assertIn("a note", outcome.result)
        self.assertEqual(outcome.metadata["tool"], "board_comment")
        self.assertEqual(outcome.metadata["board_path"], self.board_path)

    def test_dispatch_listing(self):
        card = self.store.create_card("Alpha")
        outcome = self.dispatch("board_comment", {"card_id": card["id"]})
        self.assertIn("no comments", outcome.result)

    def test_broken_store_degrades_to_error_string(self):
        blocker = self.workspace / "blocker"
        blocker.write_text("not a directory", encoding="utf-8")
        bad_path = os.path.join(str(blocker), "board.db")
        outcome = execute_tool(
            "board_comment", {"card_id": "x"},
            workspace=self.workspace, shell=self.shell,
            shell_kind=self.kind, timeout=30, max_output=8000,
            board_path=bad_path,
        )
        self.assertTrue(outcome.result.startswith("error:"))
        self.assertIn("cannot open board database", outcome.result)

    def test_board_comment_not_dispatchable_in_loop_registry(self):
        outcome = self.dispatch("board_comment", {"card_id": "x"},
                                execute=loop_execute_tool)
        self.assertIn("error: unknown tool", outcome.result)


class BoardReadCommentsTests(CommentToolTestCase):
    def test_board_read_shows_comments_section(self):
        card = self.store.create_card("Alpha")
        self.store.add_comment(card["id"], "user", "decided X")
        result = board_read(self.store, card_id=card["id"])
        self.assertIn("comments:", result)
        self.assertIn("] user: decided X", result)

    def test_board_read_shows_no_comments(self):
        card = self.store.create_card("Alpha")
        result = board_read(self.store, card_id=card["id"])
        self.assertIn("comments:", result)
        self.assertIn("(no comments)", result)


if __name__ == "__main__":
    unittest.main()