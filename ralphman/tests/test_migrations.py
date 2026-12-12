#!/usr/bin/env python3
"""Tests for ralphman.migrations: version tracking and transactional apply."""

from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
import unittest

# Make the workspace root importable so ``from ralphman import ...``
# works no matter where the test runner is started from.
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from ralphman import migrations
from ralphman.migrations import (
    AheadOfCodeError,
    Migration,
    MigrationFailure,
    Schema,
    SchemaRegistry,
    migration,
)
from ralphman.migrations import core as _core_mod
from ralphman.migrations import helpers as _helpers_mod


def _schema_with_three_migrations():
    """A small schema: v1 creates a table, v2 adds a column, v3 adds an index."""

    @migration(1, "create widgets table")
    def _v1(conn):
        conn.execute("CREATE TABLE widgets (id INTEGER PRIMARY KEY, name TEXT)")

    @migration(2, "add price column")
    def _v2(conn):
        conn.execute("ALTER TABLE widgets ADD COLUMN price REAL")

    @migration(3, "index widget name")
    def _v3(conn):
        conn.execute("CREATE INDEX idx_widgets_name ON widgets (name)")

    return Schema("widgets-test", [_v1, _v2, _v3])


def _schema_with_failing_migration():
    """v1 succeeds; v2 raises halfway through, after a successful DDL."""

    @migration(1, "create things table")
    def _v1(conn):
        conn.execute("CREATE TABLE things (id INTEGER PRIMARY KEY)")

    @migration(2, "bad migration")
    def _v2(conn):
        conn.execute("ALTER TABLE things ADD COLUMN a TEXT")
        raise RuntimeError("boom")

    return Schema("things-test", [_v1, _v2])


def _dump(conn):
    """A comparable dump of sqlite_master (schema state)."""
    rows = conn.execute(
        "SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY type, name"
    ).fetchall()
    return rows


def _user_version(conn):
    return conn.execute("PRAGMA user_version").fetchone()[0]


class MigrationTests(unittest.TestCase):
    def test_migration_requires_positive_int_version(self):
        with self.assertRaises(ValueError):
            Migration(0, "zero", lambda conn: None)
        with self.assertRaises(TypeError):
            Migration("1", "string version", lambda conn: None)
        with self.assertRaises(TypeError):
            Migration(1, "not callable", "nope")

    def test_schema_rejects_duplicate_versions(self):
        with self.assertRaises(ValueError):
            Schema("dup", [Migration(1, "a", lambda c: None),
                           Migration(1, "b", lambda c: None)])

    def test_schema_sorts_by_version(self):
        schema = Schema("sorted", [Migration(2, "b", lambda c: None),
                                   Migration(1, "a", lambda c: None)])
        self.assertEqual([m.version for m in schema.migrations], [1, 2])
        self.assertEqual(schema.latest_version, 2)

    def test_empty_schema_latest_version_is_zero(self):
        self.assertEqual(Schema("empty", []).latest_version, 0)


class MigrateTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-migrations-test-")
        self.db_path = os.path.join(self.tmpdir, "test.db")

    def tearDown(self):
        for name in os.listdir(self.tmpdir):
            os.remove(os.path.join(self.tmpdir, name))
        os.rmdir(self.tmpdir)

    def _connect(self):
        return migrations.connect(self.db_path)

    def test_empty_database_migrates_to_latest(self):
        schema = _schema_with_three_migrations()
        conn = self._connect()
        try:
            self.assertEqual(schema.current_version(conn), 0)
            schema.migrate(conn)
            self.assertEqual(schema.current_version(conn), 3)
            # v1-v3 effects are all present.
            cols = [r[1] for r in conn.execute("PRAGMA table_info(widgets)")]
            self.assertEqual(cols, ["id", "name", "price"])
            indexes = [r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='index'")]
            self.assertIn("idx_widgets_name", indexes)
        finally:
            conn.close()

    def test_step_up_from_each_version(self):
        schema = _schema_with_three_migrations()
        conn = self._connect()
        try:
            # Simulate a database sitting at version N, then migrate with a
            # schema that only knows migrations up to N+1: exactly one step.
            for n in range(3):
                conn.execute("PRAGMA user_version = %d" % n)
                partial = Schema("widgets-test", schema.migrations[: n + 1])
                partial.migrate(conn)
                self.assertEqual(partial.current_version(conn), n + 1)
        finally:
            conn.close()

    def test_migrate_twice_is_a_noop(self):
        schema = _schema_with_three_migrations()
        conn = self._connect()
        try:
            schema.migrate(conn)
            before_master = _dump(conn)
            before_version = _user_version(conn)
            schema.migrate(conn)
            self.assertEqual(_dump(conn), before_master)
            self.assertEqual(_user_version(conn), before_version)
        finally:
            conn.close()

    def test_ahead_of_code_raises_clear_error(self):
        schema = _schema_with_three_migrations()
        conn = self._connect()
        try:
            conn.execute("PRAGMA user_version = 99")
            with self.assertRaises(AheadOfCodeError) as ctx:
                schema.migrate(conn)
            message = str(ctx.exception)
            self.assertIn("99", message)
            self.assertIn("3", message)
            self.assertIn("widgets-test", message)
            # Nothing was changed.
            self.assertEqual(_user_version(conn), 99)
            self.assertEqual(_dump(conn), [])
        finally:
            conn.close()

    def test_failing_migration_leaves_database_intact(self):
        schema = _schema_with_failing_migration()
        conn = self._connect()
        try:
            # Apply v1 only; v2 is known to fail.
            Schema("things-test", schema.migrations[:1]).migrate(conn)
            self.assertEqual(_user_version(conn), 1)
            before_master = _dump(conn)

            with self.assertRaises(MigrationFailure) as ctx:
                schema.migrate(conn)  # v2 raises
            message = str(ctx.exception)
            self.assertIn("2", message)
            self.assertIn("bad migration", message)
            self.assertIn("intact", message)

            # Atomicity: user_version and schema are unchanged.
            self.assertEqual(_user_version(conn), 1)
            self.assertEqual(_dump(conn), before_master)
            # The partial ALTER TABLE from the failed migration is gone.
            cols = [r[1] for r in conn.execute("PRAGMA table_info(things)")]
            self.assertEqual(cols, ["id"])
        finally:
            conn.close()

    def test_fresh_build_equals_step_up(self):
        schema = _schema_with_three_migrations()

        # Fresh build: one connection, migrate from 0 to latest.
        fresh = self._connect()
        try:
            schema.migrate(fresh)

            # Step-up: migrate one version at a time on a separate database.
            stepped_path = os.path.join(self.tmpdir, "stepped.db")
            # Migration-style connection (autocommit); the journal-mode
            # seam keeps the throwaway database off WAL.
            stepped = migrations.connect(stepped_path, journal_mode="OFF")
            try:
                # Step up one version at a time: apply each migration
                # individually via single-migration schemas.
                for m in schema.migrations:
                    partial = Schema("widgets-test", [m])
                    partial.migrate(stepped)

                self.assertEqual(_dump(fresh), _dump(stepped))
                self.assertEqual(_user_version(fresh), _user_version(stepped))
            finally:
                stepped.close()
        finally:
            fresh.close()

    def test_non_consecutive_versions(self):
        @migration(5, "jump to 5")
        def _v5(conn):
            conn.execute("CREATE TABLE t (x)")

        @migration(10, "jump to 10")
        def _v10(conn):
            conn.execute("CREATE TABLE u (y)")

        schema = Schema("gaps", [_v5, _v10])
        conn = self._connect()
        try:
            schema.migrate(conn)
            self.assertEqual(_user_version(conn), 10)
            tables = [r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")]
            self.assertIn("t", tables)
            self.assertIn("u", tables)
        finally:
            conn.close()

    def test_connection_is_autocommit_with_timeout(self):
        conn = self._connect()
        try:
            self.assertIsNone(conn.isolation_level)
        finally:
            conn.close()

    def test_connect_defaults_to_wal(self):
        # Production default: no journal_mode argument at all.
        conn = migrations.connect(self.db_path)
        try:
            mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
            self.assertEqual(mode.lower(), "wal")
        finally:
            conn.close()

    def test_connect_journal_mode_seam(self):
        # Test-only seam: an explicit journal mode replaces the WAL
        # pragma so throwaway databases skip the close-time checkpoint.
        conn = migrations.connect(self.db_path, journal_mode="OFF")
        try:
            mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
            self.assertEqual(mode.lower(), "off")
        finally:
            conn.close()
        self.assertFalse(os.path.exists(self.db_path + "-wal"))
        self.assertFalse(os.path.exists(self.db_path + "-shm"))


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


class RegistryTests(unittest.TestCase):
    def test_register_and_get(self):
        reg = SchemaRegistry()
        schema = Schema("demo", [Migration(1, "a", lambda c: None)])
        reg.register(schema)
        self.assertIs(reg.get("demo"), schema)
        self.assertEqual(reg.names(), ["demo"])

    def test_get_unknown_raises(self):
        reg = SchemaRegistry()
        with self.assertRaises(KeyError):
            reg.get("nope")

    def test_default_registry_roundtrip(self):
        schema = Schema("registry-test-schema",
                        [Migration(1, "a", lambda c: None)])
        migrations.register(schema)
        try:
            self.assertIs(migrations.get_schema("registry-test-schema"), schema)
        finally:
            migrations.default_registry._schemas.pop("registry-test-schema", None)


class PackageSurfaceTests(unittest.TestCase):
    """The package ``__init__`` must keep re-exporting the public API.

    A future refactor that drops a name from ``ralphman.migrations``
    should fail here rather than silently break importers.
    """

    EXPECTED_EXPORTS = [
        "DEFAULT_TIMEOUT",
        "AheadOfCodeError",
        "Migration",
        "MigrationError",
        "MigrationFailure",
        "Schema",
        "SchemaRegistry",
        "add_column",
        "board_migrations",
        "chat_migrations",
        "connect",
        "create_index",
        "default_registry",
        "drop_column",
        "get_schema",
        "rebuild_table",
        "register",
        "registry",
        "rename_column",
        "rename_table",
        "migration",
    ]

    def test_all_names_present(self):
        for name in self.EXPECTED_EXPORTS:
            self.assertIn(name, migrations.__all__,
                          "%s missing from migrations.__all__" % name)
            self.assertTrue(hasattr(migrations, name),
                            "migrations.%s missing" % name)

    def test_reexports_are_the_core_and_helper_objects(self):
        # The re-exports must be the very same objects as in core.py /
        # helpers.py, not copies, so identity comparisons keep working.
        from ralphman.migrations import core as core_mod
        from ralphman.migrations import helpers as helpers_mod
        # ``default_registry`` is the package-level alias for the core
        # module's ``registry`` object; ``connect`` lives in helpers.
        aliases = {"default_registry": "registry",
                   "connect": "connect"}
        helper_names = {"add_column", "connect", "create_index",
                        "drop_column", "rebuild_table", "rename_column",
                        "rename_table"}
        for name in self.EXPECTED_EXPORTS:
            if name in ("board_migrations", "chat_migrations"):
                continue
            if name == "registry":
                # ``migrations.registry`` is the compatibility alias for
                # the core submodule; the default registry object is
                # ``migrations.default_registry``.
                self.assertIs(getattr(migrations, name), core_mod)
                continue
            if name in ("core", "helpers"):
                # The split submodules are re-exported as attributes.
                self.assertTrue(hasattr(migrations, name))
                continue
            source = aliases.get(name, name)
            mod = helpers_mod if name in helper_names else core_mod
            self.assertIs(getattr(migrations, name), getattr(mod, source),
                          "migrations.%s is not %s.%s" % (name, mod.__name__,
                                                          source))

    def test_schema_modules_registered_on_package_import(self):
        # Importing the package alone must register all four schemas.
        for schema_name in ("chats", "chat-messages", "board", "goal"):
            self.assertIsNotNone(migrations.get_schema(schema_name))


if __name__ == "__main__":
    unittest.main()