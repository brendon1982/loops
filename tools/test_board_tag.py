"""Unit tests for the card-tagging board tool (tools/board_tag.py).

Covers listing, adding, removing, comma-separated multi-name handling,
normalisation, unknown-card and missing-card_id errors, dispatch
through the chat registry, the ``board_list`` tag filter, and proof
that the tool is chat-only (never dispatchable in the loop registry).
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.board_support import get_board_store  # noqa: E402
from tools.board_tag import board_tag  # noqa: E402
from tools.board_tools import board_list  # noqa: E402
from tools.chat_registry import execute_tool  # noqa: E402
from tools.loop_registry import execute_tool as loop_execute_tool  # noqa: E402
from tools.test_tools import detect_test_shell  # noqa: E402


class TagToolTestCase(unittest.TestCase):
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


class BoardTagListTests(TagToolTestCase):
    def test_listing_untagged_card(self):
        card = self.store.create_card("Alpha")
        result = board_tag(self.store, card_id=card["id"])
        self.assertIn("no tags", result)
        self.assertIn(card["id"], result)

    def test_listing_shows_current_tags(self):
        card = self.store.create_card("Alpha")
        self.store.add_tags(card["id"], ["urgent", "bug"])
        result = board_tag(self.store, card_id=card["id"])
        self.assertIn("bug, urgent", result)


class BoardTagAddTests(TagToolTestCase):
    def test_add_single_tag(self):
        card = self.store.create_card("Alpha")
        result = board_tag(self.store, card_id=card["id"], add="urgent")
        self.assertIn("urgent", result)
        self.assertEqual(self.store.tags_for_card(card["id"]), ["urgent"])

    def test_add_comma_separated_tags(self):
        card = self.store.create_card("Alpha")
        result = board_tag(self.store, card_id=card["id"],
                           add="urgent, bug , nice-to-have")
        self.assertIn("bug", result)
        self.assertIn("nice-to-have", result)
        self.assertEqual(self.store.tags_for_card(card["id"]),
                         ["bug", "nice-to-have", "urgent"])

    def test_add_normalises_names(self):
        card = self.store.create_card("Alpha")
        result = board_tag(self.store, card_id=card["id"], add="  URGENT ")
        self.assertIn("urgent", result)
        self.assertNotIn("URGENT", result)

    def test_add_is_idempotent(self):
        card = self.store.create_card("Alpha")
        board_tag(self.store, card_id=card["id"], add="urgent")
        result = board_tag(self.store, card_id=card["id"], add="urgent")
        self.assertEqual(result, "card %s tags: urgent" % card["id"])


class BoardTagRemoveTests(TagToolTestCase):
    def test_remove_tag(self):
        card = self.store.create_card("Alpha")
        self.store.add_tags(card["id"], ["urgent", "bug"])
        result = board_tag(self.store, card_id=card["id"], remove="urgent")
        self.assertIn("bug", result)
        self.assertNotIn("urgent", result)

    def test_remove_comma_separated_tags(self):
        card = self.store.create_card("Alpha")
        self.store.add_tags(card["id"], ["urgent", "bug", "nice"])
        result = board_tag(self.store, card_id=card["id"],
                           remove="urgent, bug")
        self.assertIn("nice", result)
        self.assertNotIn("urgent", result)

    def test_remove_leaves_no_tags(self):
        card = self.store.create_card("Alpha")
        self.store.add_tags(card["id"], ["urgent"])
        result = board_tag(self.store, card_id=card["id"], remove="urgent")
        self.assertIn("no tags", result)

    def test_remove_unknown_tag_is_a_noop(self):
        card = self.store.create_card("Alpha")
        self.store.add_tags(card["id"], ["urgent"])
        result = board_tag(self.store, card_id=card["id"], remove="nope")
        self.assertIn("urgent", result)


class BoardTagErrorTests(TagToolTestCase):
    def test_missing_card_id_is_error(self):
        result = board_tag(self.store, card_id="")
        self.assertTrue(result.startswith("error:"))

    def test_unknown_card_is_error(self):
        result = board_tag(self.store, card_id="nope", add="urgent")
        self.assertTrue(result.startswith("error:"))

    def test_add_and_remove_apply_in_order(self):
        card = self.store.create_card("Alpha")
        result = board_tag(self.store, card_id=card["id"],
                           add="urgent, bug", remove="bug")
        self.assertIn("urgent", result)
        self.assertNotIn("bug", result)


class BoardTagDispatchTests(TagToolTestCase):
    def test_dispatch_through_chat_registry(self):
        card = self.store.create_card("Alpha")
        outcome = self.dispatch("board_tag",
                                {"card_id": card["id"], "add": "urgent"})
        self.assertFalse(outcome.result.startswith("error:"))
        self.assertEqual(outcome.metadata["tool"], "board_tag")
        self.assertEqual(outcome.metadata["board_path"], self.board_path)

    def test_dispatch_listing(self):
        card = self.store.create_card("Alpha")
        outcome = self.dispatch("board_tag", {"card_id": card["id"]})
        self.assertIn("no tags", outcome.result)

    def test_broken_store_degrades_to_error_string(self):
        blocker = self.workspace / "blocker"
        blocker.write_text("not a directory", encoding="utf-8")
        bad_path = os.path.join(str(blocker), "board.db")
        outcome = execute_tool(
            "board_tag", {"card_id": "x"},
            workspace=self.workspace, shell=self.shell,
            shell_kind=self.kind, timeout=30, max_output=8000,
            board_path=bad_path,
        )
        self.assertTrue(outcome.result.startswith("error:"))
        self.assertIn("cannot open board database", outcome.result)

    def test_board_tag_not_dispatchable_in_loop_registry(self):
        outcome = self.dispatch("board_tag", {"card_id": "x"},
                                execute=loop_execute_tool)
        self.assertIn("error: unknown tool", outcome.result)


class BoardListTagFilterTests(TagToolTestCase):
    def test_tag_filter_limits_the_listing(self):
        a = self.store.create_card("Alpha")
        b = self.store.create_card("Beta")
        self.store.add_tags(a["id"], ["urgent"])
        result = board_list(self.store, tag="urgent")
        self.assertIn(a["id"], result)
        self.assertNotIn(b["id"], result)

    def test_tag_filter_normalises_the_name(self):
        a = self.store.create_card("Alpha")
        self.store.add_tags(a["id"], ["urgent"])
        result = board_list(self.store, tag=" URGENT ")
        self.assertIn(a["id"], result)

    def test_tag_filter_with_unknown_tag_is_empty(self):
        self.store.create_card("Alpha")
        result = board_list(self.store, tag="nope")
        self.assertNotIn("Alpha", result)
        for column in ("backlog", "todo", "wip", "done", "failed"):
            self.assertIn("%s (0):" % column, result)

    def test_tag_filter_combines_with_column(self):
        a = self.store.create_card("Alpha", column="todo")
        b = self.store.create_card("Beta")
        self.store.add_tags(a["id"], ["urgent"])
        self.store.add_tags(b["id"], ["urgent"])
        result = board_list(self.store, column="todo", tag="urgent")
        self.assertIn(a["id"], result)
        self.assertNotIn(b["id"], result)

    def test_tag_filter_dispatches_through_registry(self):
        a = self.store.create_card("Alpha")
        self.store.add_tags(a["id"], ["urgent"])
        outcome = self.dispatch("board_list", {"tag": "urgent"})
        self.assertIn(a["id"], outcome.result)


if __name__ == "__main__":
    unittest.main()