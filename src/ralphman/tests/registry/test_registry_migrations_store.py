#!/usr/bin/env python3
"""Migration step-up tests for the registry store's schema.

Covers the ``workspace-registry`` schema migrations as seen through
:mod:`~ralphman.registry.store.RegistryStore`: a database stamped at
version 0 upgrades to the current version on store construction (the
only pre-existing state the version-1 schema must tolerate), a version-1
database upgrades through the additive dist/launch migration with its
pre-existing rows readable at the new defaults, and a fresh database
carries the full column set and unique indexes.

Every database lives in a per-test temp dir; the real data directory is
never touched.

Run with:  python -m unittest ralphman.tests.registry.test_registry_migrations_store -v
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest

sys_path_hack = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..")
sys.path.insert(0, sys_path_hack)
sys.path.insert(0, os.path.dirname(sys_path_hack))  # repo root, for shared/

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401
from ralphman.shared.testing import FakeClock  # noqa: E402

from ralphman import migrations  # noqa: E402
from ralphman.migrations import registry_migrations  # noqa: E402,F401
from ralphman.registry.store import (  # noqa: E402
    DEFAULT_DB_FILENAME,
    RegistryStore,
)

_SCHEMA_NAME = "workspace-registry"


def _user_version(conn):
    return conn.execute("PRAGMA user_version").fetchone()[0]


def _tables(conn):
    return sorted(r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' "
        "AND name NOT LIKE 'sqlite_%'"))


def _columns(conn, table):
    return [r[1] for r in conn.execute("PRAGMA table_info(%s)" % table)]


def _indexes(conn):
    return sorted(r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='index' "
        "AND name NOT LIKE 'sqlite_%'"))


class RegistryStoreMigrationsTestCase(unittest.TestCase):
    """Migration step-up behaviour of the registry store."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-registry-mig-test-")
        self.db_path = os.path.join(self.tmpdir, DEFAULT_DB_FILENAME)
        self.clock = FakeClock(1000.0)
        self.store = RegistryStore(self.db_path, journal_mode="OFF",
                                   clock=self.clock)

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_fresh_database_is_migrated_at_construction(self):
        schema = migrations.get_schema(_SCHEMA_NAME)
        conn = migrations.connect(self.db_path, journal_mode="OFF")
        try:
            self.assertEqual(schema.current_version(conn),
                             schema.latest_version)
            self.assertEqual(_user_version(conn), schema.latest_version)
            self.assertEqual(_tables(conn), ["workspaces"])
            self.assertIn("workspaces_name_unique", _indexes(conn))
            self.assertIn("workspaces_data_dir_unique", _indexes(conn))
            columns = _columns(conn, "workspaces")
            self.assertEqual(columns[:5],
                             ["id", "name", "workspace_directory",
                              "data_dir", "worktree_root"])
            # Migration 2's additive columns land at the end of the
            # table (ALTER TABLE ... ADD COLUMN appends).
            self.assertEqual(columns[5:],
                             ["port", "created", "updated",
                              "dist_dir", "launch_command"])
        finally:
            conn.close()

    def test_step_up_from_version_zero(self):
        """A database stamped at version 0 upgrades on construction.

        The registry schema starts at version 1, so the only pre-existing
        state it must tolerate is a database created before the schema
        existed (user_version 0, no workspaces table). Built on a fresh
        path: the shared setUp database is already migrated, so a
        re-stamp there would still see the workspaces table.
        """
        schema = migrations.get_schema(_SCHEMA_NAME)
        legacy_path = os.path.join(self.tmpdir, "legacy-registry.db")
        # A database at version 0 — exactly what a pre-registry
        # bootstrap leaves behind. Stamped through the sanctioned
        # connection seam; the autocommit connection writes the pragma
        # immediately, so close() does not reset it.
        conn = migrations.connect(legacy_path, journal_mode="OFF")
        try:
            conn.execute("PRAGMA user_version = 0")
            self.assertEqual(_user_version(conn), 0)
            self.assertEqual(_tables(conn), [])
        finally:
            conn.close()
        self.assertEqual(_tables(migrations.connect(legacy_path)),
                         [])

        # Rebuild the store against the stamped database: construction
        # must run the pending migration.
        store = RegistryStore(legacy_path, journal_mode="OFF",
                              clock=self.clock)
        conn = migrations.connect(legacy_path, journal_mode="OFF")
        try:
            self.assertEqual(schema.current_version(conn),
                             schema.latest_version)
            self.assertEqual(_user_version(conn), schema.latest_version)
            self.assertEqual(_tables(conn), ["workspaces"])
            self.assertIn("workspaces_name_unique", _indexes(conn))
            self.assertIn("workspaces_data_dir_unique", _indexes(conn))
        finally:
            conn.close()
        # The upgraded database is fully usable.
        entry = store.create_entry(
            name="after-upgrade",
            workspace_directory=os.path.join(self.tmpdir, "u"),
            data_dir=os.path.join(self.tmpdir, "u-data"), port=8500)
        self.assertEqual(store.get_entry(entry["id"])["name"],
                         "after-upgrade")

    def test_step_up_from_version_one_adds_the_new_columns(self):
        """A version-1 database upgrades through migration 2 on construction.

        The pre-existing row (inserted through raw SQL with the v1
        column set, before the new columns existed) must survive the
        upgrade and read back with the new fields at their defaults —
        the backward-compatibility guarantee for entries created before
        the fields existed.
        """
        schema = migrations.get_schema(_SCHEMA_NAME)
        legacy_path = os.path.join(self.tmpdir, "legacy-v1.db")
        conn = migrations.connect(legacy_path, journal_mode="OFF")
        try:
            # Migration 1's table, created directly (the store always
            # migrates on construction, so a v1 database can only be
            # built by hand — exactly the pre-existing state).
            conn.execute(
                """CREATE TABLE workspaces (
                       id TEXT PRIMARY KEY,
                       name TEXT NOT NULL,
                       workspace_directory TEXT NOT NULL,
                       data_dir TEXT NOT NULL,
                       worktree_root TEXT NOT NULL DEFAULT '',
                       port INTEGER NOT NULL,
                       created REAL NOT NULL,
                       updated REAL NOT NULL
                   )""")
            conn.execute("CREATE UNIQUE INDEX workspaces_name_unique "
                         "ON workspaces (name)")
            conn.execute("CREATE UNIQUE INDEX workspaces_data_dir_unique "
                         "ON workspaces (data_dir)")
            conn.execute(
                "INSERT INTO workspaces (id, name, workspace_directory, "
                "data_dir, worktree_root, port, created, updated) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                ("0123456789abcdef0123456789abcdef", "legacy",
                 os.path.join(self.tmpdir, "legacy-ws"),
                 os.path.join(self.tmpdir, "legacy-data"), "", 8600,
                 900.0, 900.0))
            conn.execute("PRAGMA user_version = 1")
        finally:
            conn.close()

        store = RegistryStore(legacy_path, journal_mode="OFF",
                              clock=self.clock)
        conn = migrations.connect(legacy_path, journal_mode="OFF")
        try:
            self.assertEqual(schema.current_version(conn),
                             schema.latest_version)
            self.assertEqual(_user_version(conn), schema.latest_version)
            columns = _columns(conn, "workspaces")
            self.assertEqual(columns[:5],
                             ["id", "name", "workspace_directory",
                              "data_dir", "worktree_root"])
            # Migration 2's additive columns land at the end of the
            # table (ALTER TABLE ... ADD COLUMN appends).
            self.assertEqual(columns[5:],
                             ["port", "created", "updated",
                              "dist_dir", "launch_command"])
        finally:
            conn.close()
        # The pre-existing entry is readable with the new defaults.
        entry = store.get_entry("0123456789abcdef0123456789abcdef")
        self.assertEqual(entry["name"], "legacy")
        self.assertEqual(entry["dist_dir"], "")
        self.assertEqual(entry["launch_command"], "")
        # And fully updatable.
        updated = store.update_entry(entry["id"],
                                     dist_dir=os.path.join(self.tmpdir, "d"))
        self.assertEqual(updated["dist_dir"],
                         os.path.join(self.tmpdir, "d"))


if __name__ == "__main__":
    unittest.main()
