#!/usr/bin/env python3
"""Tests for the ralphman.migrations schema-change helpers.

Covers the add/drop/rename/index/rebuild helpers and their behavior
inside a migration transaction.
"""

from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
import unittest

# Make the workspace root importable so ``from ralphman import ...``
# works no matter where the test runner is started from.
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "..", ".."))
from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from ralphman import migrations
from ralphman.migrations import (
    MigrationFailure,
    Schema,
    migration,
)
from ralphman.migrations import helpers as _helpers_mod


class SchemaChangeHelperTests(unittest.TestCase):
    """Tests for the schema-change helpers (add/drop/rename/index/rebuild)."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-helpers-test-")
        self.db_path = os.path.join(self.tmpdir, "test.db")
        self.conn = migrations.connect(self.db_path)
        self.conn.execute(
            "CREATE TABLE widgets (id INTEGER PRIMARY KEY, name TEXT, "
            "price REAL NOT NULL DEFAULT 0)")
        self.conn.execute(
            "INSERT INTO widgets (id, name, price) VALUES "
            "(1, 'anvil', 5), (2, 'hammer', 12), (3, 'saw', 20)")

    def tearDown(self):
        self.conn.close()
        for name in os.listdir(self.tmpdir):
            os.remove(os.path.join(self.tmpdir, name))
        os.rmdir(self.tmpdir)

    def _cols(self, table="widgets"):
        return [r[1] for r in self.conn.execute(
            "PRAGMA table_info(%s)" % table)]

    def _rows(self, table="widgets"):
        return self.conn.execute(
            "SELECT * FROM %s ORDER BY id" % table).fetchall()

    def _user_version(self):
        return self.conn.execute("PRAGMA user_version").fetchone()[0]

    def test_add_column_with_default_backfills_existing_rows(self):
        migrations.add_column(self.conn, "widgets", "color",
                              "TEXT NOT NULL DEFAULT 'grey'")
        self.assertIn("color", self._cols())
        rows = self.conn.execute(
            "SELECT id, color FROM widgets ORDER BY id").fetchall()
        self.assertEqual(rows, [(1, "grey"), (2, "grey"), (3, "grey")])

    def test_add_column_without_default_leaves_existing_rows_null(self):
        migrations.add_column(self.conn, "widgets", "note", "TEXT")
        self.assertIn("note", self._cols())
        notes = [r[0] for r in self.conn.execute(
            "SELECT note FROM widgets ORDER BY id").fetchall()]
        self.assertEqual(notes, [None, None, None])

    def test_drop_column_removes_column_and_preserves_other_data(self):
        migrations.drop_column(self.conn, "widgets", "price")
        self.assertEqual(self._cols(), ["id", "name"])
        self.assertEqual(self._rows(),
                         [(1, "anvil"), (2, "hammer"), (3, "saw")])

    def test_drop_column_preserves_primary_key(self):
        migrations.drop_column(self.conn, "widgets", "name")
        # id must still be the primary key after the rebuild.
        info = self.conn.execute("PRAGMA table_info(widgets)").fetchall()
        pk_cols = [r[1] for r in info if r[5]]
        self.assertEqual(pk_cols, ["id"])

    def test_drop_missing_column_raises(self):
        with self.assertRaises(ValueError):
            migrations.drop_column(self.conn, "widgets", "nope")

    def test_rename_table_updates_sqlite_master(self):
        migrations.rename_table(self.conn, "widgets", "gadgets")
        names = [r[0] for r in self.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")]
        self.assertIn("gadgets", names)
        self.assertNotIn("widgets", names)
        self.assertEqual(self._rows("gadgets"),
                         [(1, "anvil", 5.0), (2, "hammer", 12.0),
                          (3, "saw", 20.0)])

    def test_rename_column_updates_sqlite_master(self):
        migrations.rename_column(self.conn, "widgets", "name", "label")
        self.assertEqual(self._cols(), ["id", "label", "price"])
        # The rename is reflected in the stored CREATE TABLE statement.
        sql = self.conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' "
            "AND name='widgets'").fetchone()[0]
        self.assertIn("label", sql)
        self.assertNotIn("name", sql)
        self.assertEqual(self._rows(),
                         [(1, "anvil", 5.0), (2, "hammer", 12.0),
                          (3, "saw", 20.0)])

    def test_rename_column_fallback_rebuild_path(self):
        # Force the pre-3.25 rebuild path regardless of the installed
        # SQLite version, so the fallback is exercised everywhere.
        # The helper lives in the helpers module; patch it there (the
        # package __init__ re-exports names, but rename_column reads the
        # module-level global from helpers).
        original = _helpers_mod._sqlite_version_tuple
        _helpers_mod._sqlite_version_tuple = lambda: (3, 24, 0)
        try:
            migrations.rename_column(self.conn, "widgets", "name", "label")
        finally:
            _helpers_mod._sqlite_version_tuple = original
        self.assertEqual(self._cols(), ["id", "label", "price"])
        self.assertEqual(self._rows(),
                         [(1, "anvil", 5.0), (2, "hammer", 12.0),
                          (3, "saw", 20.0)])
        # No leftover rebuild table.
        leftovers = [r[0] for r in self.conn.execute(
            "SELECT name FROM sqlite_master WHERE name LIKE '_rebuild_%'")]
        self.assertEqual(leftovers, [])

    def test_rename_missing_table_or_column_raises(self):
        with self.assertRaises(ValueError):
            migrations.rename_table(self.conn, "nope", "x")
        with self.assertRaises(ValueError):
            migrations.rename_column(self.conn, "widgets", "nope", "x")

    def test_create_index_non_unique(self):
        migrations.create_index(self.conn, "idx_widgets_name",
                                "widgets", "name")
        row = self.conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='index' "
            "AND name='idx_widgets_name'").fetchone()
        self.assertIsNotNone(row)
        self.assertIn("CREATE INDEX", row[0])
        self.assertNotIn("UNIQUE", row[0])
        # Duplicate values are allowed in a non-unique index.
        self.conn.execute(
            "INSERT INTO widgets (id, name, price) VALUES (4, 'anvil', 1)")

    def test_create_index_unique_rejects_duplicates(self):
        migrations.create_index(self.conn, "uq_widgets_name",
                                "widgets", ["name"], unique=True)
        row = self.conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='index' "
            "AND name='uq_widgets_name'").fetchone()
        self.assertIn("UNIQUE", row[0])
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute(
                "INSERT INTO widgets (id, name, price) "
                "VALUES (4, 'anvil', 1)")

    def test_create_index_requires_columns(self):
        with self.assertRaises(ValueError):
            migrations.create_index(self.conn, "bad", "widgets", [])

    def test_rebuild_table_copies_data_and_preserves_primary_key(self):
        new_ddl = ("CREATE TABLE _rebuild_widgets "
                   "(id INTEGER PRIMARY KEY, label TEXT)")
        copy_sql = "INSERT INTO _rebuild_widgets (id, label) " \
                   "SELECT id, name FROM widgets"
        migrations.rebuild_table(self.conn, "widgets", new_ddl, copy_sql)
        self.assertEqual(self._cols(), ["id", "label"])
        self.assertEqual(self._rows(),
                         [(1, "anvil"), (2, "hammer"), (3, "saw")])
        info = self.conn.execute("PRAGMA table_info(widgets)").fetchall()
        pk_cols = [r[1] for r in info if r[5]]
        self.assertEqual(pk_cols, ["id"])
        # No leftover rebuild table.
        leftovers = [r[0] for r in self.conn.execute(
            "SELECT name FROM sqlite_master WHERE name LIKE '_rebuild_%'")]
        self.assertEqual(leftovers, [])

    def test_rebuild_missing_table_raises(self):
        with self.assertRaises(ValueError):
            migrations.rebuild_table(
                self.conn, "nope",
                "CREATE TABLE _rebuild_nope (x)",
                "INSERT INTO _rebuild_nope SELECT x FROM nope")

    def test_helpers_run_inside_migration_transaction(self):
        # A helper failure mid-migration must roll back both the DDL and
        # any backfilled data.
        @migration(1, "add column then fail")
        def _v1(conn):
            migrations.add_column(conn, "widgets", "color",
                                  "TEXT NOT NULL DEFAULT 'grey'")
            raise RuntimeError("boom")

        schema = Schema("helper-txn", [_v1])
        with self.assertRaises(MigrationFailure):
            schema.migrate(self.conn)
        self.assertNotIn("color", self._cols())
        self.assertEqual(self._user_version(), 0)


if __name__ == "__main__":
    unittest.main()
