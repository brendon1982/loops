#!/usr/bin/env python3
"""Step-up tests for the ``loop_config`` table drop (board migration 22).

The loop's instruction text collapsed to the ``loopPrompt`` setting in
``settings.json``; the board catalogue's ``loop_config`` table is a
shadow layer that no longer exists. These tests cover the drop: a
database predating the drop migrates cleanly with the table (and its
rows) gone, and a fully migrated database never carries it.

Run with:  python run_tests_parallel.py -k test_board_migrations_loop_config
"""

import os
import sys
import unittest

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

# The tree root hosts the shared helper modules (board_migrations_helpers,
# plus the migrations package the helper imports); the per-file discover
# run only puts this subfolder on sys.path.
_TESTS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _root in (_TESTS_DIR,
              os.path.join(_TESTS_DIR, "migrations")):
    if _root not in sys.path:
        sys.path.insert(0, _root)

from board_migrations_helpers import (  # noqa: E402
    BoardMigrationsTestCase,
    migrations,
    board_migrations,
    _user_version,
    _tables,
)


class LoopConfigDropTests(BoardMigrationsTestCase):
    """The ``loop_config`` table drop (board migration 22).

    A database at the pre-drop version with a populated ``loop_config``
    row migrates cleanly to the latest version and the table is gone;
    a fresh database never creates it.
    """

    def _migrate_to(self, conn, version):
        """Apply only the schema's migrations up to ``version``."""
        schema = board_migrations.BOARD_SCHEMA
        subset = [m for m in schema.migrations if m.version <= version]
        migrations.Schema("board", subset).migrate(conn)

    def test_pre_drop_database_drops_the_table(self):
        # A database at v21 with a populated row steps up through the
        # drop migration: no crash, the table and its rows are gone.
        schema = board_migrations.BOARD_SCHEMA
        conn = self._connect()
        try:
            self._migrate_to(conn, 21)
            conn.execute(
                "INSERT INTO loop_config (id, prompt, updated) "
                "VALUES (1, 'My own prompt.', 1.0)")
            self.assertEqual(_user_version(conn), 21)
            self.assertIn("loop_config", _tables(conn))

            schema.migrate(conn)
            self.assertEqual(_user_version(conn), schema.latest_version)
            self.assertEqual(schema.latest_version, 29)
            self.assertNotIn("loop_config", _tables(conn))
        finally:
            conn.close()

    def test_drop_is_idempotent_without_the_table(self):
        # The drop uses IF EXISTS: a database whose table was already
        # gone (dropped by a previous pass, then rewound) survives the
        # drop migration running again without failing.
        schema = board_migrations.BOARD_SCHEMA
        conn = self._connect()
        try:
            schema.migrate(conn)
            self.assertNotIn("loop_config", _tables(conn))
            # Rewind to just before the drop and re-migrate: the drop
            # runs again on a database that no longer has the table.
            conn.execute("PRAGMA user_version = 21")
            schema.migrate(conn)
            self.assertNotIn("loop_config", _tables(conn))
            self.assertEqual(_user_version(conn), 29)
        finally:
            conn.close()

    def test_fresh_database_never_creates_the_table(self):
        # A fresh database runs every migration from 0: the table is
        # created by migration 8 and dropped again by migration 22,
        # so it never exists on a fully migrated fresh database.
        schema = board_migrations.BOARD_SCHEMA
        conn = self._connect()
        try:
            schema.migrate(conn)
            self.assertEqual(_user_version(conn), schema.latest_version)
            self.assertNotIn("loop_config", _tables(conn))
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
