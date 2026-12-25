#!/usr/bin/env python3
"""Tests for the control plane's workspace registry store.

Covers: the CRUD round-trip with clock-seam timestamps, every
validation rule (name, absolute paths, port range, worktree_root /
dist_dir / launch_command handling), the uniqueness rules (name
case-insensitive, data dir via normcase) with the update-path
exclusion, the not-found / malformed-id paths, and the create-time
default resolution (omitted data_dir / port resolved under the OS
application-data convention and the registry port scan under a
permissive fake probe; explicit values still win). The probe's own
behavior (real bind, skip-on-error semantics) is tested directly in
``test_registry_defaults``. The
``workspace-registry`` schema migration step-ups live in the sibling
module ``test_registry_migrations_store`` (extracted for cohesion).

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

from ralphman.registry import defaults as registry_defaults  # noqa: E402
from ralphman.registry.store import (  # noqa: E402
    DEFAULT_DB_FILENAME,
    DuplicateEntryError,
    RegistryError,
    RegistryStore,
    WorkspaceNotFoundError,
)

#: A syntactically valid but nonexistent registry entry id.
UNKNOWN_ID = "0123456789abcdef0123456789abcdef"


class RegistryStoreTestCase(unittest.TestCase):
    """Shared temp-dir registry database lifecycle."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-registry-test-")
        self.db_path = os.path.join(self.tmpdir, DEFAULT_DB_FILENAME)
        self.clock = FakeClock(1000.0)
        self.store = RegistryStore(self.db_path, journal_mode="OFF",
                                   clock=self.clock)
        # Port resolution in these tests is about the registry scan,
        # not the OS probe: inject a permissive fake probe so the
        # assertions never depend on the machine's port usage.
        self._orig_probe = registry_defaults.probe_port_free
        registry_defaults.probe_port_free = lambda port: True

    def tearDown(self):
        registry_defaults.probe_port_free = self._orig_probe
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

    # -- create-time default resolution ---------------------------------------

    def test_create_resolves_omitted_data_dir_under_app_data(self):
        root = os.path.join(self.tmpdir, "appdata")
        orig = registry_defaults.platform_app_data_root
        registry_defaults.platform_app_data_root = (
            lambda environ=None: root)
        try:
            entry = self.store.create_entry(
                name="resolved", data_dir=None, port=None,
                workspace_directory=os.path.join(self.tmpdir, "My Project"))
        finally:
            registry_defaults.platform_app_data_root = orig
        self.assertEqual(
            entry["data_dir"],
            os.path.normpath(os.path.join(root, "RalphMan", "workspaces",
                                          "my-project")))
        self.assertIsInstance(entry["port"], int)
        self.assertGreaterEqual(entry["port"],
                                registry_defaults.PORT_SCAN_BASE)

    def test_create_disambiguates_a_data_dir_collision(self):
        root = os.path.join(self.tmpdir, "appdata")
        orig = registry_defaults.platform_app_data_root
        registry_defaults.platform_app_data_root = (
            lambda environ=None: root)
        try:
            first = self.store.create_entry(
                name="first", data_dir=None, port=None,
                workspace_directory=os.path.join(self.tmpdir, "alpha"))
            second = self.store.create_entry(
                name="second", data_dir=None, port=None,
                workspace_directory=os.path.join(self.tmpdir, "alpha"))
        finally:
            registry_defaults.platform_app_data_root = orig
        base = os.path.normpath(os.path.join(root, "RalphMan",
                                             "workspaces", "alpha"))
        self.assertEqual(first["data_dir"], base)
        self.assertEqual(second["data_dir"], base + "-2")

    def test_create_explicit_values_still_win(self):
        root = os.path.join(self.tmpdir, "appdata")
        orig = registry_defaults.platform_app_data_root
        registry_defaults.platform_app_data_root = (
            lambda environ=None: root)
        try:
            explicit_data = os.path.join(self.tmpdir, "alpha-data")
            entry = self.store.create_entry(
                name="explicit", data_dir=explicit_data, port=8123,
                workspace_directory=os.path.join(self.tmpdir, "alpha"))
        finally:
            registry_defaults.platform_app_data_root = orig
        self.assertEqual(entry["data_dir"], explicit_data)
        self.assertEqual(entry["port"], 8123)

    def test_create_port_scan_skips_claimed_ports(self):
        self._entry(port=8000)  # base claimed
        self._entry(name="beta", port=8001,
                    data_dir=os.path.join(self.tmpdir, "b-data"))
        entry = self.store.create_entry(
            name="gamma", port=None,
            workspace_directory=os.path.join(self.tmpdir, "gamma"),
            data_dir=os.path.join(self.tmpdir, "gamma-data"))
        self.assertEqual(entry["port"], 8002)

    def test_create_resolved_port_validation_still_applies_to_explicit(self):
        # Resolution only fills omitted values; explicit bad ports are
        # still rejected by the normal range check.
        with self.assertRaises(RegistryError):
            self._entry(port=70000)
        with self.assertRaises(RegistryError):
            self._entry(port="8100")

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

if __name__ == "__main__":
    unittest.main()
