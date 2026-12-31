#!/usr/bin/env python3
"""Card CRUD, per-goal databases, movement, reordering, listing, and
blocked-card tests for the Kanban board storage abstraction
(ralphman/board package).

Split out of the former ``test_board.py`` (goal: split by feature).

Run with:  python -m unittest ralphman.tests.board.test_board_cards -v
"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "..", "migrations"))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from tools.support.test_db import inspect_connect  # noqa: E402

# Import the migrations package the same way board.py does, so both refer
# to the same module object (and the same schema registry). Importing the
# package also imports board_migrations, registering its schemas.
try:
    from ralphman import migrations
except ImportError:  # running with ralphman/ itself on sys.path
    import migrations

import board_migrations  # noqa: E402,F401  (registers the schemas)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from db_template import BoardTemplateMixin  # noqa: E402
from board import (  # noqa: E402
    COLUMNS,
    BoardStore,
    CardNotFoundError,
    goal_db_path,
)


def _fid(store):
    """Create a feature and return its id (every card needs a parent)."""
    return store.create_feature("Feature")["id"]



class BoardStoreTest(BoardTemplateMixin, unittest.TestCase):
    # The shared harness (db_template.BoardTemplateMixin) builds one
    # pre-migrated template per class and copies it per test; setUp
    # provides self.tmpdir / self.board_path / self.store.

    # -- card CRUD ----------------------------------------------------------

    def test_new_store_has_no_cards(self):
        self.assertEqual(self.store.list_cards(), [])
        self.assertEqual(self.store.list_cards_by_column(),
                         {name: [] for name in COLUMNS})

    def test_create_card_defaults_to_backlog(self):
        card = self.store.create_card("First", feature_id=_fid(self.store))
        self.assertTrue(card["id"])
        self.assertEqual(card["title"], "First")
        self.assertEqual(card["description"], "")
        self.assertEqual(card["column"], "backlog")
        self.assertEqual(card["position"], 1.0)
        self.assertIsNone(card["workspace"])
        self.assertIsNone(card["instance"])
        self.assertIsNone(card["started_at"])
        self.assertIsNone(card["finished_at"])
        self.assertIsNone(card["exit_status"])
        self.assertIsNone(card["error"])

    def test_create_card_empty_title_raises(self):
        with self.assertRaises(ValueError):
            self.store.create_card("   ", feature_id=_fid(self.store))

    def test_create_card_with_description(self):
        card = self.store.create_card("T", "Some details", feature_id=_fid(self.store))
        self.assertEqual(card["description"], "Some details")

    def test_get_card_returns_record(self):
        card = self.store.create_card("Find me", feature_id=_fid(self.store))
        found = self.store.get_card(card["id"])
        self.assertEqual(found["title"], "Find me")

    def test_get_unknown_card_raises(self):
        with self.assertRaises(CardNotFoundError):
            self.store.get_card("nope")

    def test_update_card_title_and_description(self):
        card = self.store.create_card("Old", "old desc", feature_id=_fid(self.store))
        updated = self.store.update_card(card["id"], title="New",
                                         description="new desc")
        self.assertEqual(updated["title"], "New")
        self.assertEqual(updated["description"], "new desc")
        self.assertGreaterEqual(updated["updated"], card["updated"])

    def test_update_card_blank_title_raises(self):
        card = self.store.create_card("Old", feature_id=_fid(self.store))
        with self.assertRaises(ValueError):
            self.store.update_card(card["id"], title="  ")

    def test_update_unknown_card_raises(self):
        with self.assertRaises(CardNotFoundError):
            self.store.update_card("nope", title="x")

    def test_delete_card_removes_catalogue_entry(self):
        card = self.store.create_card("Doomed", feature_id=_fid(self.store))
        self.store.delete_card(card["id"])
        self.assertEqual(self.store.list_cards(), [])
        with self.assertRaises(CardNotFoundError):
            self.store.get_card(card["id"])

    def test_delete_unknown_card_raises(self):
        with self.assertRaises(CardNotFoundError):
            self.store.delete_card("nope")

    def test_board_is_sqlite(self):
        self.store.create_card("x", feature_id=_fid(self.store))
        with open(self.board_path, "rb") as fh:
            self.assertEqual(fh.read(16), b"SQLite format 3\x00")

    # -- per-goal databases ---------------------------------------------------

    def test_create_card_creates_its_goal_database(self):
        card = self.store.create_card("A", feature_id=_fid(self.store))
        path = goal_db_path(card["id"], self.store.directory)
        self.assertEqual(card["goal_db"], path)
        self.assertTrue(os.path.isfile(path))
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(16), b"SQLite format 3\x00")

    def test_goal_database_is_migrated(self):
        card = self.store.create_card("A", feature_id=_fid(self.store))
        conn = inspect_connect(card["goal_db"])
        try:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            self.assertEqual(version, board_migrations.GOAL_SCHEMA.latest_version)
            tables = sorted(r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name NOT LIKE 'sqlite_%'"))
            self.assertEqual(tables,
                             ["events", "exported", "goal", "iterations",
                              "progress"])
        finally:
            conn.close()

    def test_each_card_has_its_own_database(self):
        a = self.store.create_card("A", feature_id=_fid(self.store))
        b = self.store.create_card("B", feature_id=_fid(self.store))
        self.assertNotEqual(goal_db_path(a["id"], self.store.directory),
                            goal_db_path(b["id"], self.store.directory))
        self.assertTrue(os.path.isfile(a["goal_db"]))
        self.assertTrue(os.path.isfile(b["goal_db"]))

    def test_delete_card_removes_its_database(self):
        card = self.store.create_card("A", feature_id=_fid(self.store))
        path = card["goal_db"]
        self.assertTrue(os.path.isfile(path))
        self.store.delete_card(card["id"])
        self.assertFalse(os.path.isfile(path))

    # -- movement -------------------------------------------------------------

    def test_move_card_between_columns(self):
        card = self.store.create_card("A", feature_id=_fid(self.store))
        moved = self.store.move_card(card["id"], "todo")
        self.assertEqual(moved["column"], "todo")
        self.assertEqual(moved["position"], 1.0)

    def test_move_appends_to_end_of_column(self):
        a = self.store.create_card("A", feature_id=_fid(self.store))
        b = self.store.create_card("B", feature_id=_fid(self.store))
        self.store.move_card(a["id"], "todo")
        b = self.store.move_card(b["id"], "todo")
        self.assertEqual(b["position"], 2.0)
        todo = self.store.list_cards_by_column()["todo"]
        self.assertEqual([c["id"] for c in todo], [a["id"], b["id"]])

    def test_move_to_invalid_column_raises(self):
        card = self.store.create_card("A", feature_id=_fid(self.store))
        with self.assertRaises(ValueError):
            self.store.move_card(card["id"], "nowhere")

    def test_move_with_invalid_reason_raises(self):
        card = self.store.create_card("A", feature_id=_fid(self.store))
        with self.assertRaises(ValueError):
            self.store.move_card(card["id"], "todo", reason="because")

    def test_move_unknown_card_raises(self):
        with self.assertRaises(CardNotFoundError):
            self.store.move_card("nope", "todo")

    def test_manual_move_of_wip_card_raises(self):
        card = self.store.create_card("A", feature_id=_fid(self.store))
        self.store.move_card(card["id"], "wip", reason="scheduler")
        with self.assertRaises(ValueError) as ctx:
            self.store.move_card(card["id"], "done", reason="user")
        self.assertIn("wip card cannot be moved manually", str(ctx.exception))
        self.assertEqual(self.store.get_card(card["id"])["column"], "wip")

    def test_scheduler_reasons_may_move_wip_card(self):
        card = self.store.create_card("A", feature_id=_fid(self.store))
        self.store.move_card(card["id"], "wip", reason="scheduler")
        moved = self.store.move_card(card["id"], "done", reason="scheduler")
        self.assertEqual(moved["column"], "done")
        card = self.store.create_card("B", feature_id=_fid(self.store))
        self.store.move_card(card["id"], "wip", reason="scheduler")
        moved = self.store.move_card(card["id"], "failed", reason="stop")
        self.assertEqual(moved["column"], "failed")
        card = self.store.create_card("C", feature_id=_fid(self.store))
        self.store.move_card(card["id"], "wip", reason="scheduler")
        moved = self.store.move_card(card["id"], "failed", reason="recovery")
        self.assertEqual(moved["column"], "failed")

    def test_move_with_explicit_position_inserts_at_slot(self):
        a = self.store.create_card("A", feature_id=_fid(self.store))
        b = self.store.create_card("B", feature_id=_fid(self.store))
        c = self.store.create_card("C", feature_id=_fid(self.store))
        self.store.move_card(a["id"], "todo")  # position 1
        self.store.move_card(c["id"], "todo")  # position 2
        # Insert b at position 1.5: midpoint between a (1) and c (2).
        b = self.store.move_card(b["id"], "todo", position=1.5)
        todo = self.store.list_cards_by_column()["todo"]
        self.assertEqual([x["id"] for x in todo], [a["id"], b["id"], c["id"]])
        self.assertEqual(b["position"], 1.5)

    def test_move_with_position_before_first_card(self):
        a = self.store.create_card("A", feature_id=_fid(self.store))
        b = self.store.create_card("B", feature_id=_fid(self.store))
        self.store.move_card(a["id"], "todo")  # position 1
        b = self.store.move_card(b["id"], "todo", position=0.5)
        todo = self.store.list_cards_by_column()["todo"]
        self.assertEqual([x["id"] for x in todo], [b["id"], a["id"]])
        # Midpoint before the first card: half of the first position.
        self.assertEqual(b["position"], 0.25)

    def test_move_with_position_past_end_appends(self):
        a = self.store.create_card("A", feature_id=_fid(self.store))
        b = self.store.create_card("B", feature_id=_fid(self.store))
        self.store.move_card(a["id"], "todo")  # position 1
        b = self.store.move_card(b["id"], "todo", position=99)
        self.assertEqual(b["position"], 2.0)

    # -- reordering ------------------------------------------------------------

    def test_reorder_changes_position_within_column(self):
        a = self.store.create_card("A", feature_id=_fid(self.store))
        b = self.store.create_card("B", feature_id=_fid(self.store))
        self.store.move_card(a["id"], "todo")  # 1
        self.store.move_card(b["id"], "todo")  # 2
        b = self.store.reorder(b["id"], 0.5)
        todo = self.store.list_cards_by_column()["todo"]
        self.assertEqual([x["id"] for x in todo], [b["id"], a["id"]])

    def test_reorder_unknown_card_raises(self):
        with self.assertRaises(CardNotFoundError):
            self.store.reorder("nope", 1.0)

    def test_reorder_does_not_write_history(self):
        card = self.store.create_card("A", feature_id=_fid(self.store))
        self.store.move_card(card["id"], "todo")
        before = self.store.card_history(card["id"])
        self.store.reorder(card["id"], 0.5)
        after = self.store.card_history(card["id"])
        self.assertEqual(before, after)

    # -- listing ---------------------------------------------------------------

    def test_list_cards_grouped_by_column_in_position_order(self):
        a = self.store.create_card("A", feature_id=_fid(self.store))
        b = self.store.create_card("B", feature_id=_fid(self.store))
        c = self.store.create_card("C", feature_id=_fid(self.store))
        self.store.move_card(a["id"], "todo")
        self.store.move_card(b["id"], "done")
        self.store.move_card(c["id"], "todo", position=0.5)
        grouped = self.store.list_cards_by_column()
        self.assertEqual([x["id"] for x in grouped["todo"]],
                         [c["id"], a["id"]])
        self.assertEqual([x["id"] for x in grouped["done"]], [b["id"]])
        self.assertEqual(grouped["backlog"], [])
        self.assertEqual(grouped["wip"], [])
        self.assertEqual(grouped["failed"], [])
        # Every column is present, in board order.
        self.assertEqual(list(grouped.keys()), list(COLUMNS))

    def test_list_cards_orders_by_column_then_position(self):
        a = self.store.create_card("A", feature_id=_fid(self.store))
        b = self.store.create_card("B", feature_id=_fid(self.store))
        self.store.move_card(b["id"], "backlog", position=0.5)
        cards = self.store.list_cards()
        self.assertEqual([c["id"] for c in cards], [b["id"], a["id"]])


class BlockedCardsTest(BoardTemplateMixin, unittest.TestCase):
    """blocked_cards(): todo cards with their unmet depends_on links."""

    def test_no_blocked_cards_on_empty_board(self):
        self.assertEqual(self.store.blocked_cards(), [])

    def test_eligible_cards_are_not_blocked(self):
        free = self.store.create_card("Free", column="todo", feature_id=_fid(self.store))
        dep = self.store.create_card("Dep", column="todo", feature_id=_fid(self.store))
        dependent = self.store.create_card("Dependent", column="todo", feature_id=_fid(self.store))
        self.store.add_link(dependent["id"], dep["id"], "depends_on")
        self.store.move_card(dep["id"], "done", reason="user")
        self.assertEqual(self.store.blocked_cards(), [])
        self.assertIsNotNone(free["id"])

    def test_blocked_card_lists_unmet_dependency_titles(self):
        dep = self.store.create_card("Dependency", column="todo", feature_id=_fid(self.store))
        dependent = self.store.create_card("Dependent", column="todo", feature_id=_fid(self.store))
        self.store.add_link(dependent["id"], dep["id"], "depends_on")
        blocked = self.store.blocked_cards()
        self.assertEqual([entry["id"] for entry in blocked],
                         [dependent["id"]])
        self.assertEqual(blocked[0]["blocked_by"],
                         [{"id": dep["id"], "title": "Dependency"}])

    def test_only_unmet_dependencies_are_listed(self):
        done_dep = self.store.create_card("DoneDep", column="todo", feature_id=_fid(self.store))
        todo_dep = self.store.create_card("TodoDep", column="todo", feature_id=_fid(self.store))
        dependent = self.store.create_card("Dependent", column="todo", feature_id=_fid(self.store))
        self.store.add_link(dependent["id"], done_dep["id"], "depends_on")
        self.store.add_link(dependent["id"], todo_dep["id"], "depends_on")
        self.store.move_card(done_dep["id"], "done", reason="user")
        blocked = self.store.blocked_cards()
        self.assertEqual([entry["id"] for entry in blocked],
                         [dependent["id"]])
        self.assertEqual(blocked[0]["blocked_by"],
                         [{"id": todo_dep["id"], "title": "TodoDep"}])

    def test_non_todo_columns_are_never_blocked(self):
        dep = self.store.create_card("Dependency", column="backlog",
                                     feature_id=_fid(self.store))
        dependent = self.store.create_card("Dependent", column="backlog",
                                           feature_id=_fid(self.store))
        self.store.add_link(dependent["id"], dep["id"], "depends_on")
        self.assertEqual(self.store.blocked_cards(), [])

    def test_related_to_links_do_not_block(self):
        other = self.store.create_card("Other", column="todo",
                                       feature_id=_fid(self.store))
        card = self.store.create_card("Card", column="todo",
                                      feature_id=_fid(self.store))
        self.store.add_link(card["id"], other["id"], "related_to")
        self.assertEqual(self.store.blocked_cards(), [])

    def test_blocked_cards_are_ordered_by_position(self):
        first = self.store.create_card("First", column="todo", position=1.0,
                                       feature_id=_fid(self.store))
        second = self.store.create_card("Second", column="todo", position=2.0,
                                        feature_id=_fid(self.store))
        blocker = self.store.create_card("Blocker", column="todo",
                                         position=3.0, feature_id=_fid(self.store))
        self.store.add_link(first["id"], blocker["id"], "depends_on")
        self.store.add_link(second["id"], blocker["id"], "depends_on")
        blocked = self.store.blocked_cards()
        self.assertEqual([entry["id"] for entry in blocked],
                         [first["id"], second["id"]])


if __name__ == "__main__":
    unittest.main()
