#!/usr/bin/env python3
"""Full-text search index tests (card rows, goal rows, comment rows,
rebuild/bootstrap) for the Kanban board storage abstraction
(ralphman/board package).

Split out of the former ``test_board.py`` (goal: split by feature).

Run with:  python -m unittest ralphman.tests.board.test_board_search -v
"""

from __future__ import annotations

import logging
import os
import sys
import unittest

# Shared test bootstrap: the sanctioned path setup.
from ralphman.testing import bootstrap  # noqa: F401
from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from tools.support.test_db import inspect_connect

# Import the migrations package the same way board.py does, so both refer
# to the same module object (and the same schema registry). Importing the
# package also imports board_migrations, registering its schemas.

from ralphman.migrations import board_migrations  # (registers the schemas)
from ralphman.tests.db_template import BoardTemplateMixin
from ralphman.board import BoardStore
from ralphman.board._common import _read_goal_row

def _fid(store):
    """Create a feature and return its id (every card needs a parent)."""
    return store.create_feature("Feature")["id"]


class BoardSearchIndexTest(BoardTemplateMixin, unittest.TestCase):
    # The shared harness (db_template.BoardTemplateMixin) builds one
    # pre-migrated template per class and copies it per test; setUp
    # provides self.tmpdir / self.board_path / self.store.

    # -- full-text search index (card_search) --------------------------------

    def _index_rows(self, card_id=None):
        """Return the card_search rows, optionally for one card."""
        conn = inspect_connect(self.board_path)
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
        conn = inspect_connect(card["goal_db"])
        try:
            conn.execute(
                "INSERT OR REPLACE INTO goal (id, title, body) "
                "VALUES (1, ?, ?)", (title, body))
            conn.commit()
        finally:
            conn.close()

    def test_create_card_indexes_card_row(self):
        card = self.store.create_card("Alpha", description="about alpha",
                                      feature_id=_fid(self.store))
        rows = self._index_rows(card["id"])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][1], "card")
        self.assertIn("Alpha", rows[0][2])
        self.assertIn("about alpha", rows[0][2])

    def test_create_card_without_description_indexes_title_only(self):
        card = self.store.create_card("Alpha", feature_id=_fid(self.store))
        rows = self._index_rows(card["id"])
        self.assertEqual([(r[1], r[2]) for r in rows], [("card", "Alpha")])

    def test_update_card_refreshes_index(self):
        card = self.store.create_card("Alpha", description="old text", feature_id=_fid(self.store))
        self.store.update_card(card["id"], title="Beta",
                               description="new text")
        rows = self._index_rows(card["id"])
        self.assertEqual(len(rows), 1)
        self.assertIn("Beta", rows[0][2])
        self.assertIn("new text", rows[0][2])
        self.assertNotIn("Alpha", rows[0][2])
        self.assertNotIn("old text", rows[0][2])

    def test_delete_card_unindexes(self):
        card = self.store.create_card("Alpha", description="gone soon", feature_id=_fid(self.store))
        self.store.delete_card(card["id"])
        self.assertEqual(self._index_rows(card["id"]), [])

    def test_goal_row_is_indexed_after_refresh(self):
        card = self.store.create_card("Alpha", feature_id=_fid(self.store))
        self._write_goal_row(card, "Alpha goal", "the goal body")
        self.store.refresh_card_search(card["id"])
        rows = self._index_rows(card["id"])
        self.assertEqual([r[1] for r in rows], ["card", "goal"])
        goal_row = [r for r in rows if r[1] == "goal"][0]
        self.assertIn("Alpha goal", goal_row[2])
        self.assertIn("the goal body", goal_row[2])

    def test_refresh_replaces_stale_goal_row(self):
        card = self.store.create_card("Alpha", feature_id=_fid(self.store))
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

    def test_unreadable_goal_db_is_logged_and_degrades(self):
        """A goal db that cannot be read logs at debug; the read still None.

        The best-effort read (``_read_goal_row``) used to discard the
        sqlite error with no record; the caller's degrade-to-no-goal-row
        behavior is unchanged, only now diagnosable.
        """
        card = self.store.create_card("Alpha", feature_id=_fid(self.store))
        goal_db = card["goal_db"]
        # Replace the database with a file that is not a database at
        # all: the read fails with a real sqlite error rather than the
        # missing-row path.
        with open(goal_db, "wb") as fh:
            fh.write(b"not a sqlite database" * 16)
        with self.assertLogs("ralphman.board", level=logging.DEBUG) as logs:
            self.assertIsNone(_read_goal_row(goal_db))
        self.assertTrue(any("goal row read failed" in r.getMessage()
                            for r in logs.records))
        record = [r for r in logs.records
                  if "goal row read failed" in r.getMessage()][0]
        self.assertIsNotNone(record.exc_info)

    # -- comment indexing ----------------------------------------------------

    def test_add_comment_indexes_comment_row(self):
        card = self.store.create_card("Alpha", description="about alpha",
                                      feature_id=_fid(self.store))
        self.store.add_comment(card["id"], "user", "the review failed")
        rows = self._index_rows(card["id"])
        self.assertEqual([r[1] for r in rows], ["card", "comment"])
        comment_row = [r for r in rows if r[1] == "comment"][0]
        self.assertIn("the review failed", comment_row[2])

    def test_comments_are_found_by_fts_match(self):
        card = self.store.create_card("Alpha", feature_id=_fid(self.store))
        self.store.add_comment(card["id"], "user", "wibbly context")
        conn = inspect_connect(self.board_path, row_factory=False)
        try:
            hits = conn.execute(
                "SELECT card_id, source FROM card_search "
                "WHERE card_search MATCH ?", ("wibbly",)).fetchall()
        finally:
            conn.close()
        self.assertEqual(hits, [(card["id"], "comment")])

    def test_add_comment_joins_all_comment_texts(self):
        card = self.store.create_card("Alpha", feature_id=_fid(self.store))
        self.store.add_comment(card["id"], "user", "first note")
        self.store.add_comment(card["id"], "user", "second note")
        rows = [r for r in self._index_rows(card["id"]) if r[1] == "comment"]
        self.assertEqual(len(rows), 1)
        self.assertIn("first note", rows[0][2])
        self.assertIn("second note", rows[0][2])

    def test_refresh_card_search_picks_up_new_comment(self):
        card = self.store.create_card("Alpha", feature_id=_fid(self.store))
        self.store.refresh_card_search(card["id"])  # no comment yet
        self.assertEqual(
            [r[1] for r in self._index_rows(card["id"])], ["card"])
        self.store.add_comment(card["id"], "user", "late note")
        self.store.refresh_card_search(card["id"])
        rows = self._index_rows(card["id"])
        self.assertEqual([r[1] for r in rows], ["card", "comment"])
        self.assertIn("late note", rows[1][2])

    def test_delete_card_unindexes_comments(self):
        card = self.store.create_card("Alpha", feature_id=_fid(self.store))
        self.store.add_comment(card["id"], "user", "doomed note")
        self.store.delete_card(card["id"])
        self.assertEqual(self._index_rows(card["id"]), [])

    def test_rebuild_search_index_includes_comments(self):
        card = self.store.create_card("Alpha", feature_id=_fid(self.store))
        self.store.add_comment(card["id"], "user", "rebuilt note")
        count = self.store.rebuild_search_index()
        # card row + comment row + the feature's own index row.
        self.assertEqual(count, 3)
        rows = self._index_rows(card["id"])
        self.assertEqual([r[1] for r in rows], ["card", "comment"])

    def test_rebuild_search_index_counts_rows(self):
        a = self.store.create_card("Alpha", description="a", feature_id=_fid(self.store))
        self.store.create_card("Beta", feature_id=_fid(self.store))
        self._write_goal_row(a, "Alpha goal", "body")
        count = self.store.rebuild_search_index()
        # a: card + goal rows; b: card row; plus one feature row per
        # feature (each card carries its own).
        self.assertEqual(count, 5)
        self.assertEqual(len(self._index_rows()), 5)

    def test_rebuild_is_idempotent(self):
        self.store.create_card("Alpha", description="a", feature_id=_fid(self.store))
        first = self.store.rebuild_search_index()
        second = self.store.rebuild_search_index()
        self.assertEqual(first, second)

    def test_bootstrap_rebuilds_empty_index_with_existing_cards(self):
        """A store built over a pre-existing (unindexed) board rebuilds."""
        self.store.create_card("Alpha", description="bootstrapped",
                               feature_id=_fid(self.store))
        # Wipe the index to simulate a database created before the
        # FTS5 migration, then construct a fresh store over the same
        # directory: the bootstrap must rebuild the index.
        conn = inspect_connect(self.board_path)
        try:
            conn.execute("DELETE FROM card_search")
            conn.commit()
        finally:
            conn.close()
        BoardStore(self.board_path, journal_mode="OFF")
        conn = inspect_connect(self.board_path)
        try:
            count = conn.execute(
                "SELECT COUNT(*) FROM card_search").fetchone()[0]
        finally:
            conn.close()
        # The card row plus the feature's own index row.
        self.assertEqual(count, 2)

    def test_bootstrap_does_not_rebuild_empty_board(self):
        """No cards -> no rebuild, and construction stays cheap/safe."""
        store2 = BoardStore(self.board_path, journal_mode="OFF")  # must not raise
        self.assertEqual(store2.list_cards(), [])


if __name__ == "__main__":
    unittest.main()
