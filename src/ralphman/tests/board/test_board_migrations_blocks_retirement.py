#!/usr/bin/env python3
"""Step-up tests for the ``blocks`` link-kind retirement (board
migration 25 for ``card_links``, migration 26 for ``feature_links``)
plus the fresh-DB CHECK tightening.

The link kinds collapsed from three (``depends_on`` / ``related_to`` /
``blocks``) to two: each migration rebuilds its table with the
tightened status CHECK and deletes every ``blocks`` row, so this module
asserts the purge, the surviving rows (ids preserved), the CHECK
rejection, and the recreated indexes.

Run with:  python -m unittest ralphman.tests.board.test_board_migrations_blocks_retirement -v
"""

import os
import sqlite3
import unittest

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# The tree root hosts the shared helper modules; the per-file
# discover run only puts this subfolder on sys.path.
from board_migrations_helpers import (  # noqa: F401
    BoardMigrationsTestCase,
    migrations,
    board_migrations,
    _user_version,
    _indexes,
)


class BlocksRetirementTests(BoardMigrationsTestCase):
    def test_card_links_step_up_purges_blocks_and_tightens_check(self):
        """A database at v24 steps up through both retirement
        migrations: every ``blocks`` row in ``card_links`` is gone,
        ``depends_on`` / ``related_to`` rows survive with their ids,
        the CHECK rejects ``blocks``, and the indexes are intact."""
        schema = board_migrations.BOARD_SCHEMA
        conn = self._connect()
        try:
            partial = migrations.Schema("board", schema.migrations[:24])
            partial.migrate(conn)
            self.assertEqual(schema.current_version(conn), 24)
            conn.execute(
                "INSERT INTO card_links (id, from_id, to_id, kind, "
                "created) VALUES "
                "(1, 'a', 'b', 'depends_on', 1.0), "
                "(2, 'b', 'a', 'related_to', 2.0), "
                "(3, 'a', 'c', 'blocks', 3.0)")

            schema.migrate(conn)
            self.assertEqual(schema.current_version(conn), 29)
            rows = conn.execute(
                "SELECT id, from_id, to_id, kind FROM card_links "
                "ORDER BY id").fetchall()
            self.assertEqual(rows, [(1, "a", "b", "depends_on"),
                                    (2, "b", "a", "related_to")])
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO card_links (from_id, to_id, kind, "
                    "created) VALUES ('a', 'c', 'blocks', 4.0)")
            indexes = _indexes(conn)
            self.assertIn("idx_card_links_from_id", indexes)
            self.assertIn("idx_card_links_to_id", indexes)
        finally:
            conn.close()

    def test_feature_links_step_up_purges_blocks_and_tightens_check(self):
        """A database at v24 (the schema version that just created
        ``feature_links``) steps up through both retirement
        migrations: the feature-level purge, surviving ids, CHECK
        rejection, and indexes all match the card-level contract."""
        schema = board_migrations.BOARD_SCHEMA
        conn = self._connect()
        try:
            partial = migrations.Schema("board", schema.migrations[:24])
            partial.migrate(conn)
            self.assertEqual(schema.current_version(conn), 24)
            conn.execute(
                "INSERT INTO feature_links (id, from_id, to_id, kind, "
                "created) VALUES "
                "(1, 'fa', 'fb', 'depends_on', 1.0), "
                "(2, 'fb', 'fa', 'related_to', 2.0), "
                "(3, 'fa', 'fc', 'blocks', 3.0)")

            schema.migrate(conn)
            self.assertEqual(schema.current_version(conn), 29)
            rows = conn.execute(
                "SELECT id, from_id, to_id, kind FROM feature_links "
                "ORDER BY id").fetchall()
            self.assertEqual(rows, [(1, "fa", "fb", "depends_on"),
                                    (2, "fb", "fa", "related_to")])
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO feature_links (from_id, to_id, kind, "
                    "created) VALUES ('fa', 'fc', 'blocks', 4.0)")
            indexes = _indexes(conn)
            self.assertIn("idx_feature_links_from_id", indexes)
            self.assertIn("idx_feature_links_to_id", indexes)
        finally:
            conn.close()

    def test_fresh_database_link_checks_reject_blocks(self):
        """A fresh build never accepts the retired kind on either
        table (the CHECK shipped tightened from the start)."""
        schema = board_migrations.BOARD_SCHEMA
        conn = self._connect()
        try:
            schema.migrate(conn)
            self.assertEqual(schema.current_version(conn), 29)
            for table in ("card_links", "feature_links"):
                with self.assertRaises(sqlite3.IntegrityError):
                    conn.execute(
                        "INSERT INTO %s (from_id, to_id, kind, created) "
                        "VALUES ('x', 'y', 'blocks', 1.0)" % table)
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
