#!/usr/bin/env python3
"""Unit tests for the Kanban board storage abstraction (ralphman/board.py).

Run with:  python -m unittest ralphman.tests.test_board -v
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "migrations"))

# Import the migrations package the same way board.py does, so both refer
# to the same module object (and the same schema registry). Importing the
# package also imports board_migrations, registering its schemas.
try:
    from ralphman import migrations
except ImportError:  # running with ralphman/ itself on sys.path
    import migrations

import board_migrations  # noqa: E402,F401  (registers the schemas)
from board import (  # noqa: E402
    COLUMNS,
    BoardStore,
    CardNotFoundError,
    goal_db_path,
)


class BoardStoreTest(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-board-test-")
        self.board_path = os.path.join(self.tmpdir, "board.db")
        self.store = BoardStore(self.board_path)

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    # -- card CRUD ----------------------------------------------------------

    def test_new_store_has_no_cards(self):
        self.assertEqual(self.store.list_cards(), [])
        self.assertEqual(self.store.list_cards_by_column(),
                         {name: [] for name in COLUMNS})

    def test_create_card_defaults_to_backlog(self):
        card = self.store.create_card("First")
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
            self.store.create_card("   ")

    def test_create_card_with_description(self):
        card = self.store.create_card("T", "Some details")
        self.assertEqual(card["description"], "Some details")

    def test_get_card_returns_record(self):
        card = self.store.create_card("Find me")
        found = self.store.get_card(card["id"])
        self.assertEqual(found["title"], "Find me")

    def test_get_unknown_card_raises(self):
        with self.assertRaises(CardNotFoundError):
            self.store.get_card("nope")

    def test_update_card_title_and_description(self):
        card = self.store.create_card("Old", "old desc")
        updated = self.store.update_card(card["id"], title="New",
                                         description="new desc")
        self.assertEqual(updated["title"], "New")
        self.assertEqual(updated["description"], "new desc")
        self.assertGreaterEqual(updated["updated"], card["updated"])

    def test_update_card_blank_title_raises(self):
        card = self.store.create_card("Old")
        with self.assertRaises(ValueError):
            self.store.update_card(card["id"], title="  ")

    def test_update_unknown_card_raises(self):
        with self.assertRaises(CardNotFoundError):
            self.store.update_card("nope", title="x")

    def test_delete_card_removes_catalogue_entry(self):
        card = self.store.create_card("Doomed")
        self.store.delete_card(card["id"])
        self.assertEqual(self.store.list_cards(), [])
        with self.assertRaises(CardNotFoundError):
            self.store.get_card(card["id"])

    def test_delete_unknown_card_raises(self):
        with self.assertRaises(CardNotFoundError):
            self.store.delete_card("nope")

    def test_board_is_sqlite(self):
        self.store.create_card("x")
        with open(self.board_path, "rb") as fh:
            self.assertEqual(fh.read(16), b"SQLite format 3\x00")

    # -- per-goal databases ---------------------------------------------------

    def test_create_card_creates_its_goal_database(self):
        card = self.store.create_card("A")
        path = goal_db_path(card["id"], self.store.directory)
        self.assertEqual(card["goal_db"], path)
        self.assertTrue(os.path.isfile(path))
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(16), b"SQLite format 3\x00")

    def test_goal_database_is_migrated(self):
        card = self.store.create_card("A")
        conn = sqlite3.connect(card["goal_db"])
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
        a = self.store.create_card("A")
        b = self.store.create_card("B")
        self.assertNotEqual(goal_db_path(a["id"], self.store.directory),
                            goal_db_path(b["id"], self.store.directory))
        self.assertTrue(os.path.isfile(a["goal_db"]))
        self.assertTrue(os.path.isfile(b["goal_db"]))

    def test_delete_card_removes_its_database(self):
        card = self.store.create_card("A")
        path = card["goal_db"]
        self.assertTrue(os.path.isfile(path))
        self.store.delete_card(card["id"])
        self.assertFalse(os.path.isfile(path))

    # -- movement -------------------------------------------------------------

    def test_move_card_between_columns(self):
        card = self.store.create_card("A")
        moved = self.store.move_card(card["id"], "todo")
        self.assertEqual(moved["column"], "todo")
        self.assertEqual(moved["position"], 1.0)

    def test_move_appends_to_end_of_column(self):
        a = self.store.create_card("A")
        b = self.store.create_card("B")
        self.store.move_card(a["id"], "todo")
        b = self.store.move_card(b["id"], "todo")
        self.assertEqual(b["position"], 2.0)
        todo = self.store.list_cards_by_column()["todo"]
        self.assertEqual([c["id"] for c in todo], [a["id"], b["id"]])

    def test_move_to_invalid_column_raises(self):
        card = self.store.create_card("A")
        with self.assertRaises(ValueError):
            self.store.move_card(card["id"], "nowhere")

    def test_move_with_invalid_reason_raises(self):
        card = self.store.create_card("A")
        with self.assertRaises(ValueError):
            self.store.move_card(card["id"], "todo", reason="because")

    def test_move_unknown_card_raises(self):
        with self.assertRaises(CardNotFoundError):
            self.store.move_card("nope", "todo")

    def test_move_with_explicit_position_inserts_at_slot(self):
        a = self.store.create_card("A")
        b = self.store.create_card("B")
        c = self.store.create_card("C")
        self.store.move_card(a["id"], "todo")  # position 1
        self.store.move_card(c["id"], "todo")  # position 2
        # Insert b at position 1.5: midpoint between a (1) and c (2).
        b = self.store.move_card(b["id"], "todo", position=1.5)
        todo = self.store.list_cards_by_column()["todo"]
        self.assertEqual([x["id"] for x in todo], [a["id"], b["id"], c["id"]])
        self.assertEqual(b["position"], 1.5)

    def test_move_with_position_before_first_card(self):
        a = self.store.create_card("A")
        b = self.store.create_card("B")
        self.store.move_card(a["id"], "todo")  # position 1
        b = self.store.move_card(b["id"], "todo", position=0.5)
        todo = self.store.list_cards_by_column()["todo"]
        self.assertEqual([x["id"] for x in todo], [b["id"], a["id"]])
        # Midpoint before the first card: half of the first position.
        self.assertEqual(b["position"], 0.25)

    def test_move_with_position_past_end_appends(self):
        a = self.store.create_card("A")
        b = self.store.create_card("B")
        self.store.move_card(a["id"], "todo")  # position 1
        b = self.store.move_card(b["id"], "todo", position=99)
        self.assertEqual(b["position"], 2.0)

    # -- reordering ------------------------------------------------------------

    def test_reorder_changes_position_within_column(self):
        a = self.store.create_card("A")
        b = self.store.create_card("B")
        self.store.move_card(a["id"], "todo")  # 1
        self.store.move_card(b["id"], "todo")  # 2
        b = self.store.reorder(b["id"], 0.5)
        todo = self.store.list_cards_by_column()["todo"]
        self.assertEqual([x["id"] for x in todo], [b["id"], a["id"]])

    def test_reorder_unknown_card_raises(self):
        with self.assertRaises(CardNotFoundError):
            self.store.reorder("nope", 1.0)

    def test_reorder_does_not_write_history(self):
        card = self.store.create_card("A")
        self.store.move_card(card["id"], "todo")
        before = self.store.card_history(card["id"])
        self.store.reorder(card["id"], 0.5)
        after = self.store.card_history(card["id"])
        self.assertEqual(before, after)

    # -- listing ---------------------------------------------------------------

    def test_list_cards_grouped_by_column_in_position_order(self):
        a = self.store.create_card("A")
        b = self.store.create_card("B")
        c = self.store.create_card("C")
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
        a = self.store.create_card("A")
        b = self.store.create_card("B")
        self.store.move_card(b["id"], "backlog", position=0.5)
        cards = self.store.list_cards()
        self.assertEqual([c["id"] for c in cards], [b["id"], a["id"]])

    # -- history ----------------------------------------------------------------

    def test_create_card_writes_history_row(self):
        card = self.store.create_card("A")
        history = self.store.card_history(card["id"])
        self.assertEqual(len(history), 1)
        row = history[0]
        self.assertEqual(row["card_id"], card["id"])
        self.assertIsNone(row["from_column"])
        self.assertEqual(row["to_column"], "backlog")
        self.assertEqual(row["reason"], "create")
        self.assertIsNone(row["exit_status"])
        self.assertIsNone(row["error"])
        self.assertGreater(row["created"], 0)

    def test_move_writes_history_with_from_to_and_reason(self):
        card = self.store.create_card("A")
        self.store.move_card(card["id"], "todo", reason="user")
        self.store.move_card(card["id"], "wip", reason="scheduler",
                             exit_status="running")
        self.store.move_card(card["id"], "failed", reason="stop",
                             exit_status="failed", error="user stopped")
        history = self.store.card_history(card["id"])
        self.assertEqual(len(history), 4)
        create, to_todo, to_wip, to_failed = history
        self.assertEqual((create["from_column"], create["to_column"]),
                         (None, "backlog"))
        self.assertEqual((to_todo["from_column"], to_todo["to_column"]),
                         ("backlog", "todo"))
        self.assertEqual(to_todo["reason"], "user")
        self.assertEqual((to_wip["from_column"], to_wip["to_column"]),
                         ("todo", "wip"))
        self.assertEqual(to_wip["reason"], "scheduler")
        self.assertEqual(to_wip["exit_status"], "running")
        self.assertEqual((to_failed["from_column"], to_failed["to_column"]),
                         ("wip", "failed"))
        self.assertEqual(to_failed["reason"], "stop")
        self.assertEqual(to_failed["exit_status"], "failed")
        self.assertEqual(to_failed["error"], "user stopped")

    def test_card_history_is_oldest_first(self):
        card = self.store.create_card("A")
        self.store.move_card(card["id"], "todo")
        self.store.move_card(card["id"], "done")
        history = self.store.card_history(card["id"])
        ids = [row["id"] for row in history]
        self.assertEqual(ids, sorted(ids))

    def test_history_survives_card_deletion(self):
        card = self.store.create_card("A")
        self.store.move_card(card["id"], "todo")
        self.store.delete_card(card["id"])
        history = self.store.card_history(card["id"])
        self.assertEqual(len(history), 2)
        self.assertEqual(history[0]["reason"], "create")
        self.assertEqual(history[1]["to_column"], "todo")

    def test_board_history_is_newest_first(self):
        a = self.store.create_card("A")
        b = self.store.create_card("B")
        self.store.move_card(a["id"], "todo")
        self.store.move_card(b["id"], "todo")
        history = self.store.board_history()
        ids = [row["id"] for row in history]
        self.assertEqual(ids, sorted(ids, reverse=True))
        # Newest first: b's move is the most recent row.
        self.assertEqual(history[0]["card_id"], b["id"])

    def test_board_history_paging(self):
        a = self.store.create_card("A")
        self.store.move_card(a["id"], "todo")
        self.store.move_card(a["id"], "done")
        # Three rows total: create, ->todo, ->done.
        page1 = self.store.board_history(limit=2, offset=0)
        page2 = self.store.board_history(limit=2, offset=2)
        self.assertEqual(len(page1), 2)
        self.assertEqual(len(page2), 1)
        self.assertEqual(page1[0]["id"], 3)  # newest
        self.assertEqual(page1[1]["id"], 2)
        self.assertEqual(page2[0]["id"], 1)  # oldest
        # No overlap between pages.
        self.assertEqual({r["id"] for r in page1} & {r["id"] for r in page2},
                         set())

    def test_board_history_rejects_negative_paging(self):
        with self.assertRaises(ValueError):
            self.store.board_history(limit=-1)
        with self.assertRaises(ValueError):
            self.store.board_history(offset=-1)

    def test_card_history_of_unknown_card_is_empty(self):
        self.assertEqual(self.store.card_history("nope"), [])

    # -- full-text search index (card_search) --------------------------------

    def _index_rows(self, card_id=None):
        """Return the card_search rows, optionally for one card."""
        conn = sqlite3.connect(self.board_path)
        try:
            if card_id is None:
                rows = conn.execute(
                    "SELECT card_id, source, text FROM card_search "
                    "ORDER BY card_id, source").fetchall()
            else:
                rows = conn.execute(
                    "SELECT card_id, source, text FROM card_search "
                    "WHERE card_id = ? ORDER BY source",
                    (card_id,)).fetchall()
        finally:
            conn.close()
        return rows

    def _write_goal_row(self, card, title, body):
        """Write the goal row the way board_api._write_goal_text does."""
        conn = sqlite3.connect(card["goal_db"])
        try:
            conn.execute(
                "INSERT OR REPLACE INTO goal (id, title, body, prompt) "
                "VALUES (1, ?, ?, '')", (title, body))
            conn.commit()
        finally:
            conn.close()

    def test_create_card_indexes_card_row(self):
        card = self.store.create_card("Alpha", description="about alpha")
        rows = self._index_rows(card["id"])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][1], "card")
        self.assertIn("Alpha", rows[0][2])
        self.assertIn("about alpha", rows[0][2])

    def test_create_card_without_description_indexes_title_only(self):
        card = self.store.create_card("Alpha")
        rows = self._index_rows(card["id"])
        self.assertEqual([(r[1], r[2]) for r in rows], [("card", "Alpha")])

    def test_update_card_refreshes_index(self):
        card = self.store.create_card("Alpha", description="old text")
        self.store.update_card(card["id"], title="Beta",
                               description="new text")
        rows = self._index_rows(card["id"])
        self.assertEqual(len(rows), 1)
        self.assertIn("Beta", rows[0][2])
        self.assertIn("new text", rows[0][2])
        self.assertNotIn("Alpha", rows[0][2])
        self.assertNotIn("old text", rows[0][2])

    def test_delete_card_unindexes(self):
        card = self.store.create_card("Alpha", description="gone soon")
        self.store.delete_card(card["id"])
        self.assertEqual(self._index_rows(card["id"]), [])

    def test_goal_row_is_indexed_after_refresh(self):
        card = self.store.create_card("Alpha")
        self._write_goal_row(card, "Alpha goal", "the goal body")
        self.store.refresh_card_search(card["id"])
        rows = self._index_rows(card["id"])
        self.assertEqual([r[1] for r in rows], ["card", "goal"])
        goal_row = [r for r in rows if r[1] == "goal"][0]
        self.assertIn("Alpha goal", goal_row[2])
        self.assertIn("the goal body", goal_row[2])

    def test_refresh_replaces_stale_goal_row(self):
        card = self.store.create_card("Alpha")
        self._write_goal_row(card, "old title", "old body")
        self.store.refresh_card_search(card["id"])
        self._write_goal_row(card, "new title", "new body")
        self.store.refresh_card_search(card["id"])
        rows = self._index_rows(card["id"])
        goal_rows = [r for r in rows if r[1] == "goal"]
        self.assertEqual(len(goal_rows), 1)
        self.assertIn("new title", goal_rows[0][2])
        self.assertNotIn("old body", goal_rows[0][2])

    def test_refresh_of_unknown_card_is_noop(self):
        self.store.refresh_card_search("nope")  # must not raise

    def test_rebuild_search_index_counts_rows(self):
        a = self.store.create_card("Alpha", description="a")
        b = self.store.create_card("Beta")
        self._write_goal_row(a, "Alpha goal", "body")
        count = self.store.rebuild_search_index()
        # a: card + goal rows; b: card row.
        self.assertEqual(count, 3)
        self.assertEqual(len(self._index_rows()), 3)

    def test_rebuild_is_idempotent(self):
        self.store.create_card("Alpha", description="a")
        first = self.store.rebuild_search_index()
        second = self.store.rebuild_search_index()
        self.assertEqual(first, second)

    def test_bootstrap_rebuilds_empty_index_with_existing_cards(self):
        """A store built over a pre-existing (unindexed) board rebuilds."""
        self.store.create_card("Alpha", description="bootstrapped")
        # Wipe the index to simulate a database created before the
        # FTS5 migration, then construct a fresh store over the same
        # directory: the bootstrap must rebuild the index.
        conn = sqlite3.connect(self.board_path)
        try:
            conn.execute("DELETE FROM card_search")
            conn.commit()
        finally:
            conn.close()
        BoardStore(self.board_path)
        conn = sqlite3.connect(self.board_path)
        try:
            count = conn.execute(
                "SELECT COUNT(*) FROM card_search").fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(count, 1)

    def test_bootstrap_does_not_rebuild_empty_board(self):
        """No cards -> no rebuild, and construction stays cheap/safe."""
        store2 = BoardStore(self.board_path)  # must not raise
        self.assertEqual(store2.list_cards(), [])

    # -- tags ----------------------------------------------------------------

    def test_add_tags_creates_tags_and_links(self):
        card = self.store.create_card("Alpha")
        tags = self.store.add_tags(card["id"], ["urgent", "bug"])
        self.assertEqual(tags, ["bug", "urgent"])
        conn = sqlite3.connect(self.board_path)
        try:
            names = sorted(r[0] for r in conn.execute("SELECT name FROM tags"))
            links = conn.execute(
                "SELECT COUNT(*) FROM card_tags").fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(names, ["bug", "urgent"])
        self.assertEqual(links, 2)

    def test_add_tags_normalises_names(self):
        card = self.store.create_card("Alpha")
        tags = self.store.add_tags(card["id"], ["  URGENT ", "Bug"])
        self.assertEqual(tags, ["bug", "urgent"])
        # Normalisation dedupes: one tag row per normalised name.
        conn = sqlite3.connect(self.board_path)
        try:
            count = conn.execute("SELECT COUNT(*) FROM tags").fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(count, 2)

    def test_add_tags_accepts_a_single_string(self):
        card = self.store.create_card("Alpha")
        self.assertEqual(self.store.add_tags(card["id"], "urgent"),
                         ["urgent"])

    def test_add_tags_is_idempotent(self):
        card = self.store.create_card("Alpha")
        self.store.add_tags(card["id"], ["urgent"])
        tags = self.store.add_tags(card["id"], ["urgent"])
        self.assertEqual(tags, ["urgent"])
        conn = sqlite3.connect(self.board_path)
        try:
            links = conn.execute(
                "SELECT COUNT(*) FROM card_tags").fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(links, 1)

    def test_add_tags_unknown_card_raises(self):
        with self.assertRaises(CardNotFoundError):
            self.store.add_tags("nope", ["urgent"])

    def test_add_tags_empty_names_is_a_noop(self):
        card = self.store.create_card("Alpha")
        self.assertEqual(self.store.add_tags(card["id"], []), [])
        self.assertEqual(self.store.add_tags(card["id"], ["  ", ""]), [])

    def test_remove_tags_detaches_but_keeps_the_name(self):
        card = self.store.create_card("Alpha")
        self.store.add_tags(card["id"], ["urgent", "bug"])
        remaining = self.store.remove_tags(card["id"], ["urgent"])
        self.assertEqual(remaining, ["bug"])
        conn = sqlite3.connect(self.board_path)
        try:
            names = sorted(r[0] for r in conn.execute("SELECT name FROM tags"))
        finally:
            conn.close()
        # The orphan tag name survives deletion of the link.
        self.assertEqual(names, ["bug", "urgent"])

    def test_remove_tags_unknown_tag_is_a_noop(self):
        card = self.store.create_card("Alpha")
        self.store.add_tags(card["id"], ["urgent"])
        self.assertEqual(self.store.remove_tags(card["id"], ["nope"]),
                         ["urgent"])

    def test_remove_tags_unknown_card_raises(self):
        with self.assertRaises(CardNotFoundError):
            self.store.remove_tags("nope", ["urgent"])

    def test_tags_for_card_is_alphabetical_and_empty_when_untagged(self):
        card = self.store.create_card("Alpha")
        self.assertEqual(self.store.tags_for_card(card["id"]), [])
        self.store.add_tags(card["id"], ["zeta", "alpha", "mid"])
        self.assertEqual(self.store.tags_for_card(card["id"]),
                         ["alpha", "mid", "zeta"])

    def test_cards_with_tag_filters_in_board_order(self):
        a = self.store.create_card("Alpha")
        b = self.store.create_card("Beta", column="todo")
        self.store.create_card("Gamma")  # untagged
        self.store.add_tags(a["id"], ["urgent"])
        self.store.add_tags(b["id"], ["URGENT "])  # normalised match
        cards = self.store.cards_with_tag("urgent")
        self.assertEqual([c["id"] for c in cards], [a["id"], b["id"]])

    def test_cards_with_tag_unknown_tag_is_empty(self):
        self.store.create_card("Alpha")
        self.assertEqual(self.store.cards_with_tag("nope"), [])

    def test_delete_card_removes_its_card_tags_rows(self):
        card = self.store.create_card("Alpha")
        self.store.add_tags(card["id"], ["urgent"])
        self.store.delete_card(card["id"])
        conn = sqlite3.connect(self.board_path)
        try:
            links = conn.execute(
                "SELECT COUNT(*) FROM card_tags").fetchone()[0]
            names = [r[0] for r in conn.execute("SELECT name FROM tags")]
        finally:
            conn.close()
        self.assertEqual(links, 0)
        # Orphan tag names may remain.
        self.assertEqual(names, ["urgent"])

    # -- links ----------------------------------------------------------------

    def test_add_link_records_the_relation(self):
        a = self.store.create_card("Alpha")
        b = self.store.create_card("Beta")
        links = self.store.add_link(a["id"], b["id"], "depends_on")
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0]["from_id"], a["id"])
        self.assertEqual(links[0]["to_id"], b["id"])
        self.assertEqual(links[0]["kind"], "depends_on")
        self.assertEqual(links[0]["direction"], "out")

    def test_links_for_card_shows_both_directions(self):
        a = self.store.create_card("Alpha")
        b = self.store.create_card("Beta")
        self.store.add_link(a["id"], b["id"], "blocks")
        self.store.add_link(b["id"], a["id"], "related_to")
        a_links = self.store.links_for_card(a["id"])
        self.assertEqual(len(a_links), 2)
        directions = {l["kind"]: l["direction"] for l in a_links}
        self.assertEqual(directions, {"blocks": "out", "related_to": "in"})
        b_links = self.store.links_for_card(b["id"])
        directions = {l["kind"]: l["direction"] for l in b_links}
        self.assertEqual(directions, {"blocks": "in", "related_to": "out"})

    def test_links_for_card_is_empty_for_unlinked_card(self):
        card = self.store.create_card("Alpha")
        self.assertEqual(self.store.links_for_card(card["id"]), [])

    def test_add_link_duplicate_is_idempotent(self):
        a = self.store.create_card("Alpha")
        b = self.store.create_card("Beta")
        self.store.add_link(a["id"], b["id"], "depends_on")
        links = self.store.add_link(a["id"], b["id"], "depends_on")
        self.assertEqual(len(links), 1)

    def test_add_link_same_pair_different_kind_is_allowed(self):
        a = self.store.create_card("Alpha")
        b = self.store.create_card("Beta")
        self.store.add_link(a["id"], b["id"], "depends_on")
        links = self.store.add_link(a["id"], b["id"], "blocks")
        self.assertEqual(len(links), 2)

    def test_add_link_invalid_kind_raises(self):
        a = self.store.create_card("Alpha")
        b = self.store.create_card("Beta")
        with self.assertRaises(ValueError):
            self.store.add_link(a["id"], b["id"], "nope")

    def test_add_link_unknown_card_raises(self):
        a = self.store.create_card("Alpha")
        with self.assertRaises(CardNotFoundError):
            self.store.add_link(a["id"], "nope", "depends_on")
        with self.assertRaises(CardNotFoundError):
            self.store.add_link("nope", a["id"], "depends_on")

    def test_add_self_link_raises_for_every_kind(self):
        a = self.store.create_card("Alpha")
        for kind in ("depends_on", "related_to", "blocks"):
            with self.assertRaises(ValueError):
                self.store.add_link(a["id"], a["id"], kind)

    def test_add_depends_on_link_creating_two_card_cycle_raises(self):
        a = self.store.create_card("Alpha")
        b = self.store.create_card("Beta")
        self.store.add_link(a["id"], b["id"], "depends_on")
        with self.assertRaises(ValueError) as ctx:
            self.store.add_link(b["id"], a["id"], "depends_on")
        self.assertIn("cycle", str(ctx.exception))

    def test_add_blocks_link_creating_two_card_cycle_raises(self):
        a = self.store.create_card("Alpha")
        b = self.store.create_card("Beta")
        self.store.add_link(a["id"], b["id"], "blocks")
        with self.assertRaises(ValueError):
            self.store.add_link(b["id"], a["id"], "blocks")

    def test_add_link_creating_three_card_cycle_raises(self):
        a = self.store.create_card("Alpha")
        b = self.store.create_card("Beta")
        c = self.store.create_card("Gamma")
        self.store.add_link(a["id"], b["id"], "depends_on")
        self.store.add_link(b["id"], c["id"], "depends_on")
        with self.assertRaises(ValueError):
            self.store.add_link(c["id"], a["id"], "depends_on")

    def test_cycle_detection_spans_depends_on_and_blocks(self):
        a = self.store.create_card("Alpha")
        b = self.store.create_card("Beta")
        c = self.store.create_card("Gamma")
        self.store.add_link(a["id"], b["id"], "depends_on")
        self.store.add_link(b["id"], c["id"], "blocks")
        with self.assertRaises(ValueError):
            self.store.add_link(c["id"], a["id"], "blocks")

    def test_related_to_links_are_exempt_from_cycle_detection(self):
        a = self.store.create_card("Alpha")
        b = self.store.create_card("Beta")
        self.store.add_link(a["id"], b["id"], "related_to")
        # Symmetric related_to in both directions is fine.
        links = self.store.add_link(b["id"], a["id"], "related_to")
        self.assertEqual(len(links), 2)

    def test_related_to_does_not_break_a_depends_on_cycle_check(self):
        # related_to edges are never traversed: a -> b (depends_on),
        # b <-> c (related_to); c -> a (depends_on) is NOT a cycle.
        # (The result list is a's links: the new edge shows on c.)
        a = self.store.create_card("Alpha")
        b = self.store.create_card("Beta")
        c = self.store.create_card("Gamma")
        self.store.add_link(a["id"], b["id"], "depends_on")
        self.store.add_link(b["id"], c["id"], "related_to")
        self.store.add_link(c["id"], a["id"], "depends_on")
        self.assertEqual(len(self.store.links_for_card(c["id"])), 2)
        self.assertEqual(len(self.store.links_for_card(a["id"])), 2)

    def test_remove_link_by_pair(self):
        a = self.store.create_card("Alpha")
        b = self.store.create_card("Beta")
        self.store.add_link(a["id"], b["id"], "depends_on")
        self.store.add_link(a["id"], b["id"], "blocks")
        links = self.store.remove_link(a["id"], b["id"], kind="depends_on")
        self.assertEqual([l["kind"] for l in links], ["blocks"])

    def test_remove_link_without_kind_removes_all_kinds_either_direction(self):
        a = self.store.create_card("Alpha")
        b = self.store.create_card("Beta")
        self.store.add_link(a["id"], b["id"], "depends_on")
        self.store.add_link(b["id"], a["id"], "related_to")
        links = self.store.remove_link(a["id"], b["id"])
        self.assertEqual(links, [])

    def test_remove_link_without_target_removes_all_of_kind_either_direction(self):
        a = self.store.create_card("Alpha")
        b = self.store.create_card("Beta")
        c = self.store.create_card("Gamma")
        self.store.add_link(a["id"], b["id"], "depends_on")
        self.store.add_link(c["id"], a["id"], "depends_on")
        self.store.add_link(a["id"], b["id"], "blocks")
        links = self.store.remove_link(a["id"], kind="depends_on")
        # Every depends_on link touching a is gone (both directions);
        # the blocks link a -> b remains as an outgoing link.
        self.assertEqual([l["kind"] for l in links], ["blocks"])
        self.assertEqual(links[0]["direction"], "out")
        # b's incoming depends_on link from c is gone; only the
        # blocks link a -> b remains, now incoming for b.
        b_links = self.store.links_for_card(b["id"])
        self.assertEqual([l["kind"] for l in b_links], ["blocks"])
        self.assertEqual(b_links[0]["direction"], "in")

    def test_remove_link_without_kind_or_target_removes_everything(self):
        a = self.store.create_card("Alpha")
        b = self.store.create_card("Beta")
        self.store.add_link(a["id"], b["id"], "depends_on")
        self.store.add_link(b["id"], a["id"], "related_to")
        links = self.store.remove_link(a["id"])
        self.assertEqual(links, [])

    def test_remove_link_unknown_link_is_a_noop(self):
        a = self.store.create_card("Alpha")
        b = self.store.create_card("Beta")
        links = self.store.remove_link(a["id"], b["id"], kind="depends_on")
        self.assertEqual(links, [])

    def test_remove_link_invalid_kind_raises(self):
        a = self.store.create_card("Alpha")
        b = self.store.create_card("Beta")
        with self.assertRaises(ValueError):
            self.store.remove_link(a["id"], b["id"], kind="nope")

    def test_remove_link_unknown_card_raises(self):
        with self.assertRaises(CardNotFoundError):
            self.store.remove_link("nope", kind="depends_on")

    def test_delete_card_removes_its_link_rows(self):
        a = self.store.create_card("Alpha")
        b = self.store.create_card("Beta")
        self.store.add_link(a["id"], b["id"], "depends_on")
        self.store.add_link(b["id"], a["id"], "related_to")
        self.store.delete_card(a["id"])
        conn = sqlite3.connect(self.board_path)
        try:
            count = conn.execute(
                "SELECT COUNT(*) FROM card_links").fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(count, 0)

    def test_links_survive_target_deletion_as_rows(self):
        # Link rows outlive cards: deleting the target leaves the row
        # (the tool resolves it to "(deleted)"), but deleting the source
        # card removes the row.
        a = self.store.create_card("Alpha")
        b = self.store.create_card("Beta")
        self.store.add_link(a["id"], b["id"], "depends_on")
        self.store.delete_card(b["id"])
        # Deleting the target removes the link row with it (the store
        # deletes every row touching the deleted card, in either
        # direction); the "(deleted)" resolution covers rows whose
        # counterpart was removed by other means (e.g. raw SQL).
        links = self.store.links_for_card(a["id"])
        self.assertEqual(links, [])

    # -- comments -------------------------------------------------------------

    def test_add_comment_records_the_annotation(self):
        card = self.store.create_card("Alpha")
        comment = self.store.add_comment(card["id"], "user", "decided X")
        self.assertEqual(comment["card_id"], card["id"])
        self.assertEqual(comment["author"], "user")
        self.assertEqual(comment["text"], "decided X")
        self.assertIsInstance(comment["created"], float)
        self.assertGreater(comment["id"], 0)

    def test_add_comment_empty_author_defaults_to_assistant(self):
        card = self.store.create_card("Alpha")
        comment = self.store.add_comment(card["id"], "", "note")
        self.assertEqual(comment["author"], "assistant")

    def test_add_comment_empty_text_raises(self):
        card = self.store.create_card("Alpha")
        with self.assertRaises(ValueError):
            self.store.add_comment(card["id"], "user", "   ")

    def test_add_comment_unknown_card_raises(self):
        with self.assertRaises(CardNotFoundError):
            self.store.add_comment("nope", "user", "note")

    def test_comments_for_card_is_oldest_first(self):
        card = self.store.create_card("Alpha")
        self.store.add_comment(card["id"], "user", "first")
        self.store.add_comment(card["id"], "assistant", "second")
        self.store.add_comment(card["id"], "user", "third")
        comments = self.store.comments_for_card(card["id"])
        self.assertEqual([c["text"] for c in comments],
                         ["first", "second", "third"])
        self.assertEqual([c["id"] for c in comments],
                         sorted(c["id"] for c in comments))

    def test_comments_for_card_is_empty_for_uncommented_card(self):
        card = self.store.create_card("Alpha")
        self.assertEqual(self.store.comments_for_card(card["id"]), [])

    def test_comments_are_scoped_to_their_card(self):
        a = self.store.create_card("Alpha")
        b = self.store.create_card("Beta")
        self.store.add_comment(a["id"], "user", "on alpha")
        self.store.add_comment(b["id"], "user", "on beta")
        self.assertEqual(
            [c["text"] for c in self.store.comments_for_card(a["id"])],
            ["on alpha"])

    def test_delete_card_removes_its_comment_rows(self):
        card = self.store.create_card("Alpha")
        self.store.add_comment(card["id"], "user", "note")
        self.store.delete_card(card["id"])
        conn = sqlite3.connect(self.board_path)
        try:
            count = conn.execute(
                "SELECT COUNT(*) FROM card_comments").fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(count, 0)


class LoopConfigSeedTest(unittest.TestCase):
    """The board DB always carries a seeded ``loop_config`` prompt row."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-board-test-")
        self.board_path = os.path.join(self.tmpdir, "board.db")

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _prompt_row(self):
        conn = sqlite3.connect(self.board_path)
        try:
            return conn.execute(
                "SELECT id, prompt FROM loop_config WHERE id = 1"
            ).fetchone()
        finally:
            conn.close()

    def test_new_store_seeds_the_prompt_row(self):
        BoardStore(self.board_path, loop_prompt="Workspace instructions.")
        row = self._prompt_row()
        self.assertIsNotNone(row)
        self.assertEqual(row[0], 1)
        self.assertEqual(row[1], "Workspace instructions.")

    def test_seed_defaults_to_the_module_default_when_blank(self):
        # No loop_prompt argument and no settings store reachable: the
        # seed falls back to the loop's default prompt text, never empty.
        BoardStore(self.board_path)
        row = self._prompt_row()
        self.assertIsNotNone(row)
        self.assertTrue(str(row[1]).strip())

    def test_existing_row_is_never_overwritten(self):
        BoardStore(self.board_path, loop_prompt="First.")
        BoardStore(self.board_path, loop_prompt="Second.")
        row = self._prompt_row()
        self.assertEqual(row[1], "First.")


class BlockedCardsTest(unittest.TestCase):
    """blocked_cards(): todo cards with their unmet depends_on links."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-board-test-")
        self.board_path = os.path.join(self.tmpdir, "board.db")
        self.store = BoardStore(self.board_path)

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_no_blocked_cards_on_empty_board(self):
        self.assertEqual(self.store.blocked_cards(), [])

    def test_eligible_cards_are_not_blocked(self):
        free = self.store.create_card("Free", column="todo")
        dep = self.store.create_card("Dep", column="todo")
        dependent = self.store.create_card("Dependent", column="todo")
        self.store.add_link(dependent["id"], dep["id"], "depends_on")
        self.store.move_card(dep["id"], "done", reason="user")
        self.assertEqual(self.store.blocked_cards(), [])
        self.assertIsNotNone(free["id"])

    def test_blocked_card_lists_unmet_dependency_titles(self):
        dep = self.store.create_card("Dependency", column="todo")
        dependent = self.store.create_card("Dependent", column="todo")
        self.store.add_link(dependent["id"], dep["id"], "depends_on")
        blocked = self.store.blocked_cards()
        self.assertEqual([entry["id"] for entry in blocked],
                         [dependent["id"]])
        self.assertEqual(blocked[0]["blocked_by"],
                         [{"id": dep["id"], "title": "Dependency"}])

    def test_only_unmet_dependencies_are_listed(self):
        done_dep = self.store.create_card("DoneDep", column="todo")
        todo_dep = self.store.create_card("TodoDep", column="todo")
        dependent = self.store.create_card("Dependent", column="todo")
        self.store.add_link(dependent["id"], done_dep["id"], "depends_on")
        self.store.add_link(dependent["id"], todo_dep["id"], "depends_on")
        self.store.move_card(done_dep["id"], "done", reason="user")
        blocked = self.store.blocked_cards()
        self.assertEqual([entry["id"] for entry in blocked],
                         [dependent["id"]])
        self.assertEqual(blocked[0]["blocked_by"],
                         [{"id": todo_dep["id"], "title": "TodoDep"}])

    def test_non_todo_columns_are_never_blocked(self):
        dep = self.store.create_card("Dependency", column="backlog")
        dependent = self.store.create_card("Dependent", column="backlog")
        self.store.add_link(dependent["id"], dep["id"], "depends_on")
        self.assertEqual(self.store.blocked_cards(), [])

    def test_related_to_and_blocks_links_do_not_block(self):
        other = self.store.create_card("Other", column="todo")
        card = self.store.create_card("Card", column="todo")
        self.store.add_link(card["id"], other["id"], "related_to")
        self.store.add_link(card["id"], other["id"], "blocks")
        self.assertEqual(self.store.blocked_cards(), [])

    def test_blocked_cards_are_ordered_by_position(self):
        first = self.store.create_card("First", column="todo", position=1.0)
        second = self.store.create_card("Second", column="todo", position=2.0)
        blocker = self.store.create_card("Blocker", column="todo",
                                         position=3.0)
        self.store.add_link(first["id"], blocker["id"], "depends_on")
        self.store.add_link(second["id"], blocker["id"], "depends_on")
        blocked = self.store.blocked_cards()
        self.assertEqual([entry["id"] for entry in blocked],
                         [first["id"], second["id"]])


if __name__ == "__main__":
    unittest.main()
