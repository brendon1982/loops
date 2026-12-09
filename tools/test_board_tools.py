"""Unit tests for the six core board tools (tools/board_tools.py).

Covers each tool's happy path, the backlog-only edit rule, unique-title
lookup (zero/multiple/one matches), invalid column and unknown card
errors, and the broken-store degradation through the registry dispatch.
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.board_support import get_board_store  # noqa: E402
from tools.board_tools import (  # noqa: E402
    board_create,
    board_delete,
    board_list,
    board_move,
    board_read,
    board_update,
    read_goal_text,
)
from tools.chat_registry import execute_tool  # noqa: E402
from tools.loop_registry import execute_tool as loop_execute_tool  # noqa: E402
from tools.test_tools import detect_test_shell  # noqa: E402


class BoardToolTestCase(unittest.TestCase):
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


class BoardListTests(BoardToolTestCase):
    def test_empty_board_lists_all_columns(self):
        result = board_list(self.store)
        for column in ("backlog", "todo", "wip", "done", "failed"):
            self.assertIn(f"{column} (0):", result)

    def test_cards_grouped_by_column_in_board_order(self):
        board_list(self.store)  # noqa: B018 - keep import used
        self.store.create_card("Alpha", column="backlog")
        self.store.create_card("Beta", column="todo")
        self.store.create_card("Gamma", column="wip")
        result = board_list(self.store)
        self.assertIn("backlog (1):", result)
        self.assertIn("todo (1):", result)
        self.assertIn("wip (1):", result)
        self.assertIn("done (0):", result)
        self.assertIn("failed (0):", result)
        self.assertIn("Alpha", result)
        self.assertIn("Gamma", result)
        # Board order: backlog appears before todo before wip.
        self.assertLess(result.index("backlog"), result.index("todo"))
        self.assertLess(result.index("todo"), result.index("wip"))

    def test_column_filter(self):
        self.store.create_card("Alpha", column="backlog")
        self.store.create_card("Beta", column="todo")
        result = board_list(self.store, column="todo")
        self.assertIn("Beta", result)
        self.assertNotIn("Alpha", result)
        self.assertNotIn("backlog (", result)

    def test_search_filters_on_title_substring(self):
        self.store.create_card("Fix SSE dedupe")
        self.store.create_card("Fix websocket reconnect")
        self.store.create_card("Unrelated card")
        result = board_list(self.store, search="sse")
        self.assertIn("Fix SSE dedupe", result)
        self.assertNotIn("websocket", result)
        self.assertNotIn("Unrelated", result)

    def test_limit_truncates_with_marker(self):
        for index in range(5):
            self.store.create_card(f"Card {index}")
        result = board_list(self.store, limit=2)
        self.assertIn("3 more card(s) not shown", result)

    def test_invalid_column_is_error(self):
        result = board_list(self.store, column="nowhere")
        self.assertTrue(result.startswith("error:"))
        self.assertIn("invalid column", result)

    def test_bad_limit_is_error(self):
        self.assertTrue(board_list(self.store, limit=0).startswith("error:"))
        self.assertTrue(board_list(self.store, limit="x").startswith("error:"))


class BoardReadTests(BoardToolTestCase):
    def test_happy_path_by_card_id(self):
        card = self.store.create_card("Alpha", "a description")
        result = board_read(self.store, card_id=card["id"])
        self.assertIn("card:", result)
        self.assertIn("Alpha", result)
        self.assertIn("a description", result)
        self.assertIn("goal:", result)
        self.assertIn("history", result)
        # Creation records a history row.
        self.assertIn("create", result)

    def test_unique_title_lookup(self):
        card = self.store.create_card("Unique title")
        result = board_read(self.store, title="Unique title")
        self.assertIn(card["id"], result)

    def test_zero_title_matches_is_error(self):
        result = board_read(self.store, title="Nope")
        self.assertTrue(result.startswith("error:"))
        self.assertIn("no card with title", result)

    def test_multiple_title_matches_is_error(self):
        self.store.create_card("Dup")
        self.store.create_card("Dup")
        result = board_read(self.store, title="Dup")
        self.assertTrue(result.startswith("error:"))
        self.assertIn("matches 2 cards", result)

    def test_missing_identifiers_is_error(self):
        result = board_read(self.store)
        self.assertTrue(result.startswith("error:"))
        self.assertIn("card_id or title is required", result)

    def test_unknown_card_id_is_error(self):
        result = board_read(self.store, card_id="deadbeef")
        self.assertTrue(result.startswith("error:"))
        self.assertIn("deadbeef", result)

    def test_goal_text_included(self):
        card = self.store.create_card("Alpha")
        from tools.board_tools import write_goal_text
        write_goal_text(card["goal_db"], "Goal title", "Goal body", "Goal prompt")
        result = board_read(self.store, card_id=card["id"])
        self.assertIn("Goal title", result)
        self.assertIn("Goal body", result)
        self.assertIn("Goal prompt", result)

    def test_history_limit_returns_most_recent_rows(self):
        card = self.store.create_card("Alpha")
        self.store.move_card(card["id"], "todo", reason="user")
        self.store.move_card(card["id"], "wip", reason="user")
        result = board_read(self.store, card_id=card["id"], history_limit=1)
        # create + 2 moves = 3 rows; only the most recent one is shown.
        self.assertIn("most recent 1 of 3", result)


class BoardCreateTests(BoardToolTestCase):
    def test_happy_path_defaults_to_backlog(self):
        result = board_create(self.store, title="New card")
        self.assertIn("created card:", result)
        self.assertIn("New card", result)
        self.assertIn("backlog", result)
        cards = self.store.list_cards()
        self.assertEqual(len(cards), 1)
        self.assertEqual(cards[0]["column"], "backlog")
        # The goal database exists and the goal text was written.
        self.assertTrue(os.path.isfile(cards[0]["goal_db"]))
        goal = read_goal_text(cards[0]["goal_db"])
        self.assertEqual(goal["title"], "New card")

    def test_goal_text_fields(self):
        result = board_create(self.store, title="Card", goal_title="GT",
                              body="BODY", prompt="PROMPT")
        card = self.store.list_cards()[0]
        goal = read_goal_text(card["goal_db"])
        self.assertEqual(goal, {"title": "GT", "body": "BODY",
                                "prompt": "PROMPT"})
        self.assertIn("BODY", result)

    def test_todo_column_allowed(self):
        board_create(self.store, title="Queued", column="todo")
        self.assertEqual(self.store.list_cards()[0]["column"], "todo")

    def test_invalid_column_is_error(self):
        result = board_create(self.store, title="X", column="nowhere")
        self.assertTrue(result.startswith("error:"))
        self.assertIn("invalid column", result)

    def test_empty_title_is_error(self):
        result = board_create(self.store, title="   ")
        self.assertTrue(result.startswith("error:"))

    def test_position_insert_slot(self):
        self.store.create_card("First")
        self.store.create_card("Third")
        board_create(self.store, title="Second", position=1.5)
        positions = [c["position"] for c in self.store.list_cards()]
        self.assertEqual(positions, sorted(positions))
        self.assertEqual(positions[1], 1.5)

    def test_bad_position_is_error(self):
        result = board_create(self.store, title="X", position="abc")
        self.assertTrue(result.startswith("error:"))
        self.assertIn("position", result)


class BoardUpdateTests(BoardToolTestCase):
    def test_happy_path_backlog_card(self):
        card = self.store.create_card("Old title", "old desc")
        result = board_update(self.store, card_id=card["id"],
                              title="New title", description="new desc")
        self.assertIn("updated card:", result)
        updated = self.store.get_card(card["id"])
        self.assertEqual(updated["title"], "New title")
        self.assertEqual(updated["description"], "new desc")

    def test_goal_text_update(self):
        card = self.store.create_card("Alpha")
        board_update(self.store, card_id=card["id"], body="new body",
                     prompt="new prompt")
        goal = read_goal_text(card["goal_db"])
        self.assertEqual(goal["body"], "new body")
        self.assertEqual(goal["prompt"], "new prompt")
        # The goal title follows the card title when only the card
        # title is edited.
        board_update(self.store, card_id=card["id"], title="Renamed")
        goal = read_goal_text(card["goal_db"])
        self.assertEqual(goal["title"], "Renamed")

    def test_backlog_only_edit_rule(self):
        card = self.store.create_card("Alpha")
        self.store.move_card(card["id"], "todo", reason="user")
        result = board_update(self.store, card_id=card["id"], title="Nope")
        self.assertTrue(result.startswith("error:"))
        self.assertIn("only backlog cards are editable", result)
        # The card is unchanged.
        self.assertEqual(self.store.get_card(card["id"])["title"], "Alpha")

    def test_unknown_card_is_error(self):
        result = board_update(self.store, card_id="deadbeef", title="X")
        self.assertTrue(result.startswith("error:"))

    def test_nothing_to_update_is_error(self):
        card = self.store.create_card("Alpha")
        result = board_update(self.store, card_id=card["id"])
        self.assertTrue(result.startswith("error:"))
        self.assertIn("nothing to update", result)

    def test_missing_card_id_is_error(self):
        result = board_update(self.store, card_id="")
        self.assertTrue(result.startswith("error:"))


class BoardDeleteTests(BoardToolTestCase):
    def test_happy_path_removes_card_and_goal_db(self):
        card = self.store.create_card("Doomed")
        goal_db = card["goal_db"]
        self.assertTrue(os.path.isfile(goal_db))
        result = board_delete(self.store, card_id=card["id"])
        self.assertIn("deleted card", result)
        self.assertEqual(self.store.list_cards(), [])
        self.assertFalse(os.path.isfile(goal_db))

    def test_history_rows_survive(self):
        card = self.store.create_card("Doomed")
        board_delete(self.store, card_id=card["id"])
        history = self.store.card_history(card["id"])
        self.assertTrue(history)
        self.assertEqual(history[0]["reason"], "create")

    def test_unknown_card_is_error(self):
        result = board_delete(self.store, card_id="deadbeef")
        self.assertTrue(result.startswith("error:"))

    def test_missing_card_id_is_error(self):
        result = board_delete(self.store, card_id="")
        self.assertTrue(result.startswith("error:"))


class BoardMoveTests(BoardToolTestCase):
    def test_happy_path_records_user_reason(self):
        card = self.store.create_card("Alpha")
        result = board_move(self.store, card_id=card["id"], column="todo")
        self.assertIn("moved card", result)
        self.assertIn("todo", result)
        self.assertEqual(self.store.get_card(card["id"])["column"], "todo")
        history = self.store.card_history(card["id"])
        self.assertEqual(history[-1]["reason"], "user")
        self.assertEqual(history[-1]["from_column"], "backlog")
        self.assertEqual(history[-1]["to_column"], "todo")

    def test_reorder_within_column(self):
        first = self.store.create_card("First")
        self.store.create_card("Second")
        # Slot 5.0 is past the end of the column, so the card is appended
        # after the last card (position 2.0 -> 3.0).
        board_move(self.store, card_id=first["id"], column="backlog",
                   position=5.0)
        self.assertEqual(self.store.get_card(first["id"])["position"], 3.0)
        # A slot between the two cards inserts at the midpoint between
        # the card at that slot (2.0) and its predecessor (0.0).
        board_move(self.store, card_id=first["id"], column="backlog",
                   position=1.5)
        self.assertEqual(self.store.get_card(first["id"])["position"], 0.75)

    def test_invalid_column_is_error(self):
        card = self.store.create_card("Alpha")
        result = board_move(self.store, card_id=card["id"], column="nowhere")
        self.assertTrue(result.startswith("error:"))
        self.assertIn("invalid column", result)

    def test_unknown_card_is_error(self):
        result = board_move(self.store, card_id="deadbeef", column="todo")
        self.assertTrue(result.startswith("error:"))

    def test_missing_column_is_error(self):
        card = self.store.create_card("Alpha")
        result = board_move(self.store, card_id=card["id"], column="")
        self.assertTrue(result.startswith("error:"))


class RegistryDispatchTests(BoardToolTestCase):
    """The tools are dispatchable through execute_tool()."""

    def test_all_six_dispatch_through_chat_registry(self):
        outcome = self.dispatch("board_create", {"title": "Dispatched"})
        self.assertIn("created card:", outcome.result)
        card_id = self.store.list_cards()[0]["id"]
        for name, arguments in (
            ("board_list", {}),
            ("board_read", {"card_id": card_id}),
            ("board_update", {"card_id": card_id, "title": "Renamed"}),
            ("board_move", {"card_id": card_id, "column": "todo"}),
            ("board_delete", {"card_id": card_id}),
        ):
            outcome = self.dispatch(name, arguments)
            # board_read output legitimately contains "error:" as a record
            # field label, so only a leading error prefix counts as failure.
            self.assertFalse(outcome.result.startswith("error:"), name)
            self.assertEqual(outcome.metadata["tool"], name)

    def test_broken_store_degrades_to_error_string(self):
        """A missing/broken store never raises out of the tool."""
        blocker = self.workspace / "blocker"
        blocker.write_text("not a directory", encoding="utf-8")
        bad_path = os.path.join(str(blocker), "board.db")
        for name, arguments in (
            ("board_list", {}),
            ("board_read", {"card_id": "x"}),
            ("board_create", {"title": "x"}),
            ("board_update", {"card_id": "x"}),
            ("board_delete", {"card_id": "x"}),
            ("board_move", {"card_id": "x", "column": "todo"}),
        ):
            outcome = self.dispatch(name, arguments)
            # execute_tool with the bad path:
            outcome = execute_tool(
                name, arguments,
                workspace=self.workspace, shell=self.shell,
                shell_kind=self.kind, timeout=30, max_output=8000,
                board_path=bad_path,
            )
            self.assertTrue(outcome.result.startswith("error:"), name)
            self.assertIn("cannot open board database", outcome.result)

    def test_board_tools_not_dispatchable_in_loop_registry(self):
        for name in ("board_list", "board_read", "board_create",
                     "board_update", "board_delete", "board_move"):
            outcome = self.dispatch(name, {}, execute=loop_execute_tool)
            self.assertIn("error: unknown tool", outcome.result)


if __name__ == "__main__":
    unittest.main()
