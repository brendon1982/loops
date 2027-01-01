#!/usr/bin/env python3
"""Step-up test for the archived-feature-status CHECK extension
(board migration 27, ``_add_archived_feature_status``).

The migration rebuilds the ``features`` table with ``archived`` added
to the status CHECK (the retired ``reviewing`` status is kept as a
write-vocabulary member for the stranded-status remap). This module
proves the constraint itself on a database that lived at the previous
version — a fresh DB would hide a registration gap.

Run with:  python -m unittest ralphman.tests.board.test_board_migrations_archived_status -v
"""

import sqlite3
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
    _user_version,
)


class ArchivedFeatureStatusTests(BoardMigrationsTestCase):
    #: The schema version just before the archived-status extension.
    _PREVIOUS_VERSION = 26

    def _insert_feature(self, conn, feature_id, title, status, when=1.0):
        conn.execute(
            "INSERT INTO features (id, title, description, status, "
            "position, needs_attention, created, updated) "
            "VALUES (?, ?, '', ?, ?, 0, ?, ?)",
            (feature_id, title, status, when, when, when))

    def test_step_up_extends_status_check_and_preserves_rows(self):
        """A database at v26 steps up: the CHECK accepts ``archived``
        (and keeps the legacy ``reviewing``), rejects bogus statuses,
        and pre-existing rows survive with their ids and statuses."""
        schema = board_migrations.BOARD_SCHEMA
        conn = self._connect()
        try:
            partial = migrations.Schema("board", schema.migrations[
                :self._PREVIOUS_VERSION])
            partial.migrate(conn)
            self.assertEqual(schema.current_version(conn),
                             self._PREVIOUS_VERSION)
            self._insert_feature(conn, "feat-old", "Old feature", "draft")
            self._insert_feature(conn, "feat-run", "Running feature",
                                 "running", when=2.0)

            schema.migrate(conn)
            self.assertEqual(schema.current_version(conn), 29)

            # Existing rows survived the rebuild.
            rows = dict((r[0], (r[1], r[2])) for r in conn.execute(
                "SELECT id, title, status FROM features ORDER BY id"))
            self.assertEqual(rows, {"feat-old": ("Old feature", "draft"),
                                    "feat-run": ("Running feature",
                                                 "running")})

            # The extended CHECK accepts archived ...
            self._insert_feature(conn, "feat-arch", "Archived feature",
                                 "archived", when=3.0)
            # ... keeps the legacy reviewing member ...
            self._insert_feature(conn, "feat-rev", "Reviewing feature",
                                 "reviewing", when=4.0)
            # ... and still rejects anything else.
            with self.assertRaises(sqlite3.IntegrityError):
                self._insert_feature(conn, "feat-bogus", "Bogus", "nope",
                                     when=5.0)
        finally:
            conn.close()

    def test_fresh_database_status_check_accepts_archived(self):
        """A fresh build carries the extension from the start:
        ``archived`` inserts cleanly, a bogus status does not."""
        schema = board_migrations.BOARD_SCHEMA
        conn = self._connect()
        try:
            schema.migrate(conn)
            self.assertEqual(_user_version(conn), 29)
            self._insert_feature(conn, "feat-arch", "Archived", "archived")
            with self.assertRaises(sqlite3.IntegrityError):
                self._insert_feature(conn, "feat-bogus", "Bogus", "nope")
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
