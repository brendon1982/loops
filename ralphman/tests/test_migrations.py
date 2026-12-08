#!/usr/bin/env python3
"""Tests for ralphman.migrations: version tracking and transactional apply."""

from __future__ import annotations

import os
import sqlite3
import tempfile
import unittest

from ralphman import migrations
from ralphman.migrations import (
    AheadOfCodeError,
    Migration,
    MigrationFailure,
    Schema,
    SchemaRegistry,
    migration,
)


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
            stepped = sqlite3.connect(stepped_path, isolation_level=None)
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
            migrations.registry._schemas.pop("registry-test-schema", None)


if __name__ == "__main__":
    unittest.main()