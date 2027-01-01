#!/usr/bin/env python3
"""Step-up test for the retired-attention-status CHECK rebuild
(board migration 29, ``_retire_attention_feature_status``).

The migration remaps every existing ``attention`` row to ``running``
and rebuilds the ``features`` table with ``attention`` dropped from
the status CHECK (the retired ``reviewing`` status stays for the
stranded-status remap). This module proves the remap and the
constraint itself on a database that lived at the previous version —
a fresh DB would hide a registration gap.

Run with:  python -m unittest ralphman.tests.board.test_board_migrations_attention_retirement -v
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


class RetiredAttentionStatusTests(BoardMigrationsTestCase):
    #: The schema version just before the attention-status retirement.
    _PREVIOUS_VERSION = 28

    def _insert_feature(self, conn, feature_id, title, status, when=1.0):
        conn.execute(
            "INSERT INTO features (id, title, description, status, "
            "position, needs_attention, created, updated) "
            "VALUES (?, ?, '', ?, ?, 0, ?, ?)",
            (feature_id, title, status, when, when, when))

    def test_step_up_remaps_attention_rows_and_tightens_check(self):
        """A database at v28 steps up: stranded ``attention`` rows are
        remapped to ``running``, the other rows survive with their
        statuses, and the rebuilt CHECK rejects ``attention``."""
        schema = board_migrations.BOARD_SCHEMA
        conn = self._connect()
        try:
            partial = migrations.Schema("board", schema.migrations[
                :self._PREVIOUS_VERSION])
            partial.migrate(conn)
            self.assertEqual(schema.current_version(conn),
                             self._PREVIOUS_VERSION)
            self._insert_feature(conn, "feat-att", "Attention feature",
                                 "attention")
            self._insert_feature(conn, "feat-old", "Old feature", "draft",
                                 when=2.0)
            self._insert_feature(conn, "feat-rev", "Reviewing feature",
                                 "reviewing", when=3.0)

            schema.migrate(conn)
            self.assertEqual(schema.current_version(conn), 29)

            # The attention row was remapped; every other row survived.
            rows = dict((r[0], (r[1], r[2])) for r in conn.execute(
                "SELECT id, title, status FROM features ORDER BY id"))
            self.assertEqual(rows, {
                "feat-att": ("Attention feature", "running"),
                "feat-old": ("Old feature", "draft"),
                "feat-rev": ("Reviewing feature", "reviewing")})

            # The rebuilt CHECK still accepts the live statuses ...
            self._insert_feature(conn, "feat-run2", "Running feature",
                                 "running", when=4.0)
            # ... keeps the legacy reviewing member ...
            self._insert_feature(conn, "feat-rev2", "Reviewing two",
                                 "reviewing", when=5.0)
            # ... and now rejects attention (plus anything else bogus).
            with self.assertRaises(sqlite3.IntegrityError):
                self._insert_feature(conn, "feat-att2", "Attention two",
                                     "attention", when=6.0)
            with self.assertRaises(sqlite3.IntegrityError):
                self._insert_feature(conn, "feat-bogus", "Bogus", "nope",
                                     when=7.0)
        finally:
            conn.close()

    def test_fresh_database_status_check_rejects_attention(self):
        """A fresh build carries the retirement from the start:
        a live status inserts cleanly while ``attention`` (and any
        other bogus status) raises."""
        schema = board_migrations.BOARD_SCHEMA
        conn = self._connect()
        try:
            schema.migrate(conn)
            self.assertEqual(_user_version(conn), 29)
            self._insert_feature(conn, "feat-run", "Running", "running")
            with self.assertRaises(sqlite3.IntegrityError):
                self._insert_feature(conn, "feat-att", "Attention",
                                     "attention")
            with self.assertRaises(sqlite3.IntegrityError):
                self._insert_feature(conn, "feat-bogus", "Bogus", "nope")
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
