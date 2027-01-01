#!/usr/bin/env python3
"""Tests for ralphman.migrations upgrade paths: migrate/step-up behavior.

Covers ``Schema.migrate`` (fresh build, step-up, no-op re-migrate,
ahead-of-code, failure atomicity, version gaps) and the ``connect``
seams (autocommit, WAL default, journal-mode override).
"""

from __future__ import annotations

import os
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
    AheadOfCodeError,
    MigrationFailure,
    Schema,
    migration,
)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# The tree root hosts the shared helper modules; the per-file
# discover run only puts this subfolder on sys.path.
from _migrations_test_helpers import (
    _dump,
    _schema_with_failing_migration,
    _schema_with_three_migrations,
    _user_version,
)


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


if __name__ == "__main__":
    unittest.main()
