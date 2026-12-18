#!/usr/bin/env python3
"""Tests for the control plane's workspace registry store.

Covers: the CRUD round-trip with clock-seam timestamps, every
validation rule (name, absolute paths, port range, worktree_root /
dist_dir / launch_command handling), the uniqueness rules (name
case-insensitive, data dir via normcase) with the update-path
exclusion, the not-found / malformed-id paths, and the migration
step-ups for the ``workspace-registry`` schema (a database stamped at
version 0 upgrades to the current version on store construction, and a
database at version 1 upgrades through the additive dist/launch
migration with its pre-existing rows readable at the new defaults).

Every database lives in a per-test temp dir; the real data directory
is never touched.

Run with:  python -m unittest ralphman.tests.test_registry_store -v
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest

sys_path_hack = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, sys_path_hack)
sys.path.insert(0, os.path.dirname(sys_path_hack))  # repo root, for shared/

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401
from shared.testing import FakeClock  # noqa: E402

from ralphman import migrations  # noqa: E402
from ralphman.migrations import registry_migrations  # noqa: E402,F401
from ralphman.registry.store import (  # noqa: E402
    DEFAULT_DB_FILENAME,
    DuplicateEntryError,
    RegistryError,
    RegistryStore,
    WorkspaceNotFoundError,
)

#: A syntactically valid but nonexistent registry entry id.
UNKNOWN_ID = "0123456789abcdef0123456789abcdef"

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


class RegistryStoreTestCase(unittest.TestCase):
    """Shared temp-dir registry database lifecycle."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-registry-test-")
        self.db_path = os.path.join(self.tmpdir, DEFAULT_DB_FILENAME)
        self.clock = FakeClock(1000.0)
        self.store = RegistryStore(self.db_path, journal_mode="OFF",
                                   clock=self.clock)

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _entry(self, **overrides):
        """Create a registry entry with sensible defaults."""
        values = {
            "name": "alpha",
            "workspace_directory": os.path.join(self.tmpdir, "alpha"),
            "data_dir": os.path.join(self.tmpdir, "alpha-data"),
            "port": 8100,
        }
        values.update(overrides)
        return self.store.create_entry(**values)

    # -- CRUD round-trip -----------------------------------------------------

    def test_create_get_list_delete_round_trip(self):
        created = self._entry()
        self.assertRegex(created["id"], r"^[0-9a-f]{32}$")
        self.assertEqual(created["name"], "alpha")
        self.assertEqual(created["port"], 8100)
        self.assertEqual(created["worktree_root"], "")
        self.assertEqual(created["dist_dir"], "")
        self.assertEqual(created["launch_command"], "")
        fetched = self.store.get_entry(created["id"])
        self.assertEqual(fetched, created)
        listed = self.store.list_entries()
        self.assertEqual([e["id"] for e in listed], [created["id"]])
        self.store.delete_entry(created["id"])
        self.assertEqual(self.store.list_entries(), [])
        with self.assertRaises(WorkspaceNotFoundError):
            self.store.get_entry(created["id"])

    def test_timestamps_come_from_the_clock_seam(self):
        created = self._entry()
        self.assertEqual(created["created"], 1000.0)
        self.assertEqual(created["updated"], 1000.0)
        self.clock.advance(42.0)
        updated = self.store.update_entry(created["id"], port=8200)
        self.assertEqual(updated["created"], 1000.0)
        self.assertEqual(updated["updated"], 1042.0)

    def test_list_entries_ordered_by_name_case_insensitive(self):
        self._entry(name="beta", data_dir=os.path.join(self.tmpdir, "b-data"))
        self._entry(name="Alpha",
                    workspace_directory=os.path.join(self.tmpdir, "a2"),
                    data_dir=os.path.join(self.tmpdir, "a-data"))
        names = [e["name"] for e in self.store.list_entries()]
        self.assertEqual(names, ["Alpha", "beta"])

    def test_update_partial_fields_leave_others_unchanged(self):
        entry = self._entry(worktree_root=os.path.join(self.tmpdir, "wt"))
        self.clock.advance(5.0)
        updated = self.store.update_entry(entry["id"], port=8300)
        self.assertEqual(updated["name"], "alpha")
        self.assertEqual(updated["workspace_directory"],
                         os.path.join(self.tmpdir, "alpha"))
        self.assertEqual(updated["data_dir"],
                         os.path.join(self.tmpdir, "alpha-data"))
        self.assertEqual(updated["worktree_root"],
                         os.path.join(self.tmpdir, "wt"))
        self.assertEqual(updated["port"], 8300)

    def test_dist_and_launch_command_round_trip(self):
        dist = os.path.join(self.tmpdir, "dist")
        entry = self._entry(dist_dir=dist,
                            launch_command="python server.py --root .")
        self.assertEqual(entry["dist_dir"], dist)
        self.assertEqual(entry["launch_command"],
                         "python server.py --root .")
        fetched = self.store.get_entry(entry["id"])
        self.assertEqual(fetched["dist_dir"], dist)
        self.assertEqual(fetched["launch_command"],
                         "python server.py --root .")

    def test_empty_string_clears_dist_and_launch_to_derived_defaults(self):
        entry = self._entry(
            dist_dir=os.path.join(self.tmpdir, "dist"),
            launch_command="python server.py")
        cleared = self.store.update_entry(entry["id"], dist_dir="",
                                          launch_command="")
        self.assertEqual(cleared["dist_dir"], "")
        self.assertEqual(cleared["launch_command"], "")
        # ``None`` means "unchanged"; it must not re-clear them.
        unchanged = self.store.update_entry(entry["id"], port=8450)
        self.assertEqual(unchanged["dist_dir"], "")
        self.assertEqual(unchanged["launch_command"], "")

    def test_dist_dir_must_be_absolute_when_set(self):
        with self.assertRaises(RegistryError):
            self._entry(dist_dir="relative/dist")
        with self.assertRaises(RegistryError):
            self._entry(dist_dir=42)
        # Empty is the legal "not set" value (derived default applies).
        self.assertEqual(self._entry(dist_dir="")["dist_dir"], "")

    def test_launch_command_must_be_a_quote_free_string(self):
        for bad in (42, ["python"], {"a": "b"}):
            with self.subTest(launch_command=bad):
                with self.assertRaises(RegistryError):
                    self._entry(launch_command=bad)
        for bad in ('python "server.py"', "python 'server.py'"):
            with self.subTest(launch_command=bad):
                with self.assertRaises(RegistryError):
                    self._entry(launch_command=bad)
        # Blank normalises to the derived-default empty string.
        self.assertEqual(self._entry(launch_command="   ")
                         ["launch_command"], "")

    def test_worktree_root_empty_string_disables_the_feature(self):
        entry = self._entry(worktree_root=os.path.join(self.tmpdir, "wt"))
        self.assertEqual(entry["worktree_root"],
                         os.path.join(self.tmpdir, "wt"))
        disabled = self.store.update_entry(entry["id"], worktree_root="")
        self.assertEqual(disabled["worktree_root"], "")
        # ``None`` means "unchanged"; it must not clear the field again.
        unchanged = self.store.update_entry(entry["id"], port=8400)
        self.assertEqual(unchanged["worktree_root"], "")

    # -- validation ----------------------------------------------------------

    def test_name_must_be_a_non_empty_string(self):
        for bad in (None, "", "   ", 42):
            with self.subTest(name=bad):
                with self.assertRaises(RegistryError):
                    self._entry(name=bad)

    def test_relative_paths_rejected(self):
        with self.assertRaises(RegistryError):
            self._entry(workspace_directory="relative/dir")
        with self.assertRaises(RegistryError):
            self._entry(data_dir="relative/data")
        with self.assertRaises(RegistryError):
            self._entry(worktree_root="relative/wt")

    def test_missing_paths_rejected(self):
        for field in ("workspace_directory", "data_dir"):
            with self.subTest(field=field):
                with self.assertRaises(RegistryError):
                    self._entry(**{field: ""})

    def test_port_range_sanity(self):
        for bad in (0, -1, 65536, "8100", 8100.0):
            with self.subTest(port=bad):
                with self.assertRaises(RegistryError):
                    self._entry(port=bad)
        # bool is an int subclass but never a valid port.
        with self.assertRaises(RegistryError):
            self._entry(port=True)
        # Range endpoints are valid.
        self.assertEqual(self._entry(port=1)["port"], 1)
        self.assertEqual(self._entry(name="gamma", port=65535,
                                     data_dir=os.path.join(self.tmpdir,
                                                           "g-data"))["port"],
                         65535)

    def test_duplicate_name_rejected_case_insensitively(self):
        self._entry(name="alpha")
        with self.assertRaises(DuplicateEntryError):
            self._entry(name="ALPHA", data_dir=os.path.join(self.tmpdir,
                                                            "other-data"),
                        workspace_directory=os.path.join(self.tmpdir, "other"))
        # The rejection is a RegistryError (400-shaped) parent too.
        with self.assertRaises(RegistryError):
            self._entry(name="alpha", data_dir=os.path.join(self.tmpdir,
                                                            "yet-other"))

    def test_duplicate_data_dir_rejected_via_normcase(self):
        self._entry()
        other = os.path.join(self.tmpdir, "other")
        with self.assertRaises(DuplicateEntryError):
            self._entry(name="beta", workspace_directory=other,
                        data_dir=os.path.join(self.tmpdir, "alpha-data"))
        # normcase: case differences on the same location are the same dir.
        alpha_dir = os.path.join(self.tmpdir, "alpha-data")
        with self.assertRaises(DuplicateEntryError):
            self._entry(name="beta", workspace_directory=other,
                        data_dir=alpha_dir.upper())

    def test_update_keeps_the_entry_s_own_values(self):
        entry = self._entry()
        # Updating name to the entry's own (differently cased) name must
        # not trip the uniqueness check against itself.
        renamed = self.store.update_entry(entry["id"], name="Alpha")
        self.assertEqual(renamed["name"], "Alpha")

    def test_update_rejects_collision_with_another_entry(self):
        self._entry()
        other = self._entry(name="beta",
                            data_dir=os.path.join(self.tmpdir, "b-data"))
        with self.assertRaises(DuplicateEntryError):
            self.store.update_entry(other["id"], name="alpha")
        with self.assertRaises(DuplicateEntryError):
            self.store.update_entry(
                other["id"],
                data_dir=os.path.join(self.tmpdir, "alpha-data"))

    def test_update_unknown_id_raises_not_found(self):
        with self.assertRaises(WorkspaceNotFoundError):
            self.store.update_entry(UNKNOWN_ID, port=8100)

    # -- id / lookup paths ------------------------------------------------------

    def test_malformed_ids_are_treated_as_not_found(self):
        for bad in (None, "", "not-an-id", "abc", "A" * 32,
                    "0123456789abcdef0123456789abcde"):
            with self.subTest(id=bad):
                with self.assertRaises(WorkspaceNotFoundError):
                    self.store.get_entry(bad)

    def test_get_unknown_id_raises_not_found(self):
        with self.assertRaises(WorkspaceNotFoundError):
            self.store.get_entry(UNKNOWN_ID)

    def test_delete_unknown_id_raises_not_found(self):
        with self.assertRaises(WorkspaceNotFoundError):
            self.store.delete_entry(UNKNOWN_ID)

    # -- migrations -------------------------------------------------------------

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
