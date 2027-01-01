#!/usr/bin/env python3
"""Step-up test for the card_history ``detail`` column (board
migration 28, ``_add_history_detail_column``).

The migration adds a nullable ``detail`` column (per-row JSON extras;
the ``worktree_created`` feature-history rows carry the branch and
worktree path) to the append-only ``card_history`` table. This module
proves the column on a database that lived at the previous version —
a fresh DB would hide a registration gap (AGENTS.md migration rule) —
and that pre-existing history rows survive with a ``NULL`` detail.

Run with:  python -m unittest ralphman.tests.board.test_board_migrations_history_detail -v
"""

import unittest

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# The tree root hosts the shared helper modules; the per-file
# discover run only puts this subfolder on sys.path.
from board_migrations_helpers import (  # noqa: F401
    BoardMigrationsTestCase,
    migrations,
    board_migrations,
    _columns,
)


class HistoryDetailColumnTests(BoardMigrationsTestCase):
    #: The schema version just before the detail-column migration.
    _PREVIOUS_VERSION = 27

    def _insert_history_row(self, conn, card_id, reason, created=1.0):
        conn.execute(
            "INSERT INTO card_history (card_id, from_column, to_column, "
            "reason, exit_status, error, created) "
            "VALUES (?, NULL, 'todo', ?, NULL, NULL, ?)",
            (card_id, reason, created))

    def test_step_up_adds_detail_column_and_preserves_rows(self):
        """A database at v27 steps up: ``card_history`` gains the
        ``detail`` column, pre-existing rows keep a ``NULL`` detail,
        and new rows can carry JSON in it."""
        schema = board_migrations.BOARD_SCHEMA
        conn = self._connect()
        try:
            # Simulate an older version: apply only migrations up to
            # v27 (the detail column does not exist yet).
            partial = migrations.Schema("board", schema.migrations[
                :self._PREVIOUS_VERSION])
            partial.migrate(conn)
            self.assertEqual(schema.current_version(conn),
                             self._PREVIOUS_VERSION)
            self.assertNotIn("detail", _columns(conn, "card_history"))
            self._insert_history_row(conn, "c1", "create")

            schema.migrate(conn)
            self.assertEqual(schema.current_version(conn), 29)
            self.assertIn("detail", _columns(conn, "card_history"))

            # The pre-existing row survived with a NULL detail.
            row = conn.execute(
                "SELECT card_id, reason, detail FROM card_history "
                "WHERE card_id = 'c1'").fetchone()
            self.assertEqual(tuple(row), ("c1", "create", None))

            # The column is writable with JSON text.
            conn.execute(
                "INSERT INTO card_history (card_id, from_column, "
                "to_column, reason, exit_status, error, created, detail) "
                "VALUES ('f1', 'draft', 'draft', 'worktree_created', "
                "NULL, NULL, 2.0, ?)",
                ('{"branch": "feature/f1", "worktree_path": "/wt/f1"}',))
            row = conn.execute(
                "SELECT detail FROM card_history "
                "WHERE card_id = 'f1'").fetchone()
            self.assertEqual(row[0],
                             '{"branch": "feature/f1", '
                             '"worktree_path": "/wt/f1"}')
        finally:
            conn.close()

    def test_fresh_database_has_detail_column(self):
        """A fresh build carries the column from the start."""
        schema = board_migrations.BOARD_SCHEMA
        conn = self._connect()
        try:
            schema.migrate(conn)
            self.assertEqual(schema.current_version(conn), 29)
            self.assertIn("detail", _columns(conn, "card_history"))
        finally:
            conn.close()

    def test_step_up_is_idempotent_on_rewound_database(self):
        """A database rewound below the migration re-applies it without
        failing (the add-column guard tolerates the existing column)."""
        schema = board_migrations.BOARD_SCHEMA
        conn = self._connect()
        try:
            schema.migrate(conn)
            self._insert_history_row(conn, "c1", "create")
            conn.execute("PRAGMA user_version = %d"
                         % (self._PREVIOUS_VERSION - 1))
            schema.migrate(conn)
            self.assertEqual(schema.current_version(conn), 29)
            self.assertIn("detail", _columns(conn, "card_history"))
            # The pre-existing row survived the re-migration.
            row = conn.execute(
                "SELECT detail FROM card_history WHERE card_id = 'c1'"
            ).fetchone()
            self.assertIsNone(row[0])
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
