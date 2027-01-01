#!/usr/bin/env python3
"""Registry create-race retry tests: the bounded re-resolve on a lost race.

Extracted from ``test_registry_store.py`` (split by cohesion: these
tests exercise one behavior — the create-time race retry over
default-resolved fields — with store-internal seams, unlike the
module's public CRUD/validation surface). The shared temp-dir base
lives in ``registry_store_helpers.py``.

The races are simulated at the store's own seams
(``_resolve_defaults`` / ``_check_unique`` / ``_insert_entry``): a
concurrent writer commits a conflicting row between the store's
resolution scan and its INSERT, exactly as a second tab's create would
across processes.

Every database lives in a per-test temp dir; the real data directory
is never touched.

Run with:  python -m unittest ralphman.tests.registry.test_registry_store_race -v
"""

from __future__ import annotations

import os
import sys
import unittest

sys_path_hack = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..")
sys.path.insert(0, sys_path_hack)
sys.path.insert(0, os.path.dirname(sys_path_hack))  # repo root, for shared/

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401,E402

from registry_store_helpers import RegistryStoreTestCase  # noqa: E402

from ralphman.registry import defaults as registry_defaults  # noqa: E402
from ralphman.registry import store as store_module  # noqa: E402
from ralphman.registry.store import (  # noqa: E402
    DuplicateEntryError,
    RegistryStore,
)


class RegistryStoreRaceRetryTestCase(RegistryStoreTestCase):
    """Create-time race retry: re-resolve bounded, explicit never."""

    def test_create_retries_when_a_default_loses_a_uniqueness_race(self):
        # The resolution scan and the INSERT are not one transaction: a
        # concurrent writer can commit a row between them. The store
        # must re-resolve the defaults and retry instead of surfacing
        # the database-level uniqueness violation. The race is
        # simulated at the store seam: after the pre-write check passes,
        # a concurrent create commits a row claiming the resolved data
        # dir, so the INSERT hits the data_dir unique index and the
        # store must resolve again (getting the ``-2`` disambiguation).
        root = os.path.join(self.tmpdir, "appdata")
        orig_root = registry_defaults.platform_app_data_root
        orig_resolve = RegistryStore._resolve_defaults
        orig_check = RegistryStore._check_unique
        tmpdir = self.tmpdir
        attempts = []
        racer_claimed = []

        def recording_resolve(self, workspace_directory, data_dir, port):
            resolved = orig_resolve(self, workspace_directory, data_dir,
                                    port)
            attempts.append(resolved)
            return resolved

        def check_then_claim(_self, name, data_dir, exclude_id=None):
            # The pre-write check passes (nothing claimed yet), then the
            # racer commits its claim on the resolved data dir before
            # the INSERT runs. Once per create: a permanent blocker
            # would be caught by the pre-write check on later attempts,
            # not by the unique index — which is what this test's
            # success path must exercise.
            if not racer_claimed:
                racer_claimed.append(True)
                orig_check(_self, name, data_dir, exclude_id=exclude_id)
                resolved_data_dir, resolved_port = attempts[-1]
                with _self._db() as conn:
                    conn.execute(
                        "INSERT INTO workspaces (id, name, "
                        "workspace_directory, data_dir, worktree_root, "
                        "dist_dir, launch_command, port, created, "
                        "updated) VALUES (?, ?, ?, ?, '', '', '', ?, 0, 0)",
                        ("f" * 32, "racer",
                         os.path.join(tmpdir, "racer"),
                         resolved_data_dir, resolved_port))
            else:
                orig_check(_self, name, data_dir, exclude_id=exclude_id)

        registry_defaults.platform_app_data_root = (
            lambda environ=None: root)
        RegistryStore._resolve_defaults = recording_resolve
        RegistryStore._check_unique = check_then_claim
        try:
            entry = self.store.create_entry(
                name="raced", data_dir=None, port=None,
                workspace_directory=os.path.join(tmpdir, "alpha"))
        finally:
            registry_defaults.platform_app_data_root = orig_root
            RegistryStore._resolve_defaults = orig_resolve
            RegistryStore._check_unique = orig_check
        base = os.path.normpath(os.path.join(root, "RalphMan",
                                             "workspaces", "alpha"))
        self.assertEqual(len(attempts), 2)
        self.assertEqual(attempts[1][0], base + "-2")
        self.assertEqual(entry["data_dir"], base + "-2")
        # Both rows survive: the racer's and the retried create's.
        names = sorted(row["name"] for row in self.store.list_entries())
        self.assertEqual(names, ["raced", "racer"])

    def test_create_gives_up_after_a_bounded_number_of_attempts(self):
        # A permanently conflicting state must exhaust the bounded
        # attempts and surface the error, never loop forever. Each
        # attempt resolves a data dir, then the hook commits a racer
        # row claiming it (fixed id, so re-resolution keeps resolving
        # the same candidate and the re-claim replaces the row instead
        # of failing on the id); the create's own insert then hits the
        # data_dir unique index. Every attempt loses the same race.
        orig_resolve = RegistryStore._resolve_defaults
        orig_check = RegistryStore._check_unique
        tmpdir = self.tmpdir
        attempts = []

        def recording_resolve(self, workspace_directory, data_dir, port):
            resolved = orig_resolve(self, workspace_directory, data_dir,
                                    port)
            attempts.append(resolved)
            return resolved

        def check_then_claim(_self, name, data_dir, exclude_id=None):
            orig_check(_self, name, data_dir, exclude_id=exclude_id)
            resolved_data_dir, resolved_port = attempts[-1]
            with _self._db() as conn:
                conn.execute(
                    "INSERT OR REPLACE INTO workspaces (id, name, "
                    "workspace_directory, data_dir, worktree_root, "
                    "dist_dir, launch_command, port, created, "
                    "updated) VALUES (?, ?, ?, ?, '', '', '', ?, 0, 0)",
                    ("e" * 32, "blocker",
                     os.path.join(tmpdir, "blocker"),
                     resolved_data_dir, resolved_port))

        RegistryStore._resolve_defaults = recording_resolve
        RegistryStore._check_unique = check_then_claim
        try:
            with self.assertRaises(DuplicateEntryError):
                self.store.create_entry(
                    name="doomed", data_dir=None, port=None,
                    workspace_directory=os.path.join(tmpdir,
                                                     "doomed"))
        finally:
            RegistryStore._resolve_defaults = orig_resolve
            RegistryStore._check_unique = orig_check
        self.assertEqual(len(attempts), store_module._CREATE_MAX_ATTEMPTS)

    def test_explicit_colliding_data_dir_is_not_retried(self):
        # An explicit collision is a user-facing 400/409, not a race:
        # no retry loop, the error surfaces from the pre-write check.
        self._entry()
        orig_resolve = RegistryStore._resolve_defaults
        calls = []

        def resolve_spy(self, workspace_directory, data_dir, port):
            calls.append((data_dir, port))
            return orig_resolve(self, workspace_directory, data_dir, port)

        RegistryStore._resolve_defaults = resolve_spy
        try:
            with self.assertRaises(DuplicateEntryError):
                self.store.create_entry(
                    name="beta", workspace_directory=os.path.join(
                        self.tmpdir, "beta"),
                    data_dir=os.path.join(self.tmpdir, "alpha-data"),
                    port=8123)
        finally:
            RegistryStore._resolve_defaults = orig_resolve
        # Every value explicit: the pre-write check rejected the
        # collision before any insert, and nothing was resolved or
        # retried at all.
        self.assertEqual(calls, [])

    def test_insert_race_on_an_explicit_port_fails_without_retry(self):
        # A database-level uniqueness violation the defaults cannot fix
        # (here: a port claimed behind the store's back by a concurrent
        # create between the pre-write check and the INSERT) must
        # surface immediately as DuplicateEntryError — never a retry
        # loop against state the resolution cannot change. The race is
        # simulated at the insert seam.
        orig_check = RegistryStore._check_unique
        orig_insert = RegistryStore._insert_entry
        tmpdir = self.tmpdir
        insert_calls = []
        claimed = []

        def check_then_claim(_self, name, data_dir, exclude_id=None):
            # The pre-write check passes, then a concurrent create's
            # claim on the explicit data dir commits before the INSERT.
            orig_check(_self, name, data_dir, exclude_id=exclude_id)
            if not claimed:
                claimed.append(True)
                with _self._db() as conn:
                    conn.execute(
                        "INSERT INTO workspaces (id, name, "
                        "workspace_directory, data_dir, worktree_root, "
                        "dist_dir, launch_command, port, created, "
                        "updated) VALUES (?, ?, ?, ?, '', '', '', ?, 0, 0)",
                        ("d" * 32, "squatter",
                         os.path.join(tmpdir, "squatter"),
                         data_dir, 8000))

        def counting_insert(self, name, workspace_directory, data_dir,
                            worktree_root, dist_dir, launch_command,
                            port):
            insert_calls.append(port)
            return orig_insert(self, name, workspace_directory, data_dir,
                               worktree_root, dist_dir, launch_command,
                               port)

        RegistryStore._check_unique = check_then_claim
        RegistryStore._insert_entry = counting_insert
        try:
            with self.assertRaises(DuplicateEntryError):
                self.store.create_entry(
                    name="latecomer", workspace_directory=os.path.join(
                        tmpdir, "latecomer"),
                    data_dir=os.path.join(tmpdir, "alpha-data"),
                    port=8000)
        finally:
            RegistryStore._check_unique = orig_check
            RegistryStore._insert_entry = orig_insert
        # Exactly one insert attempt: an explicit value's collision is
        # never retried, even when it arrives as a database-level
        # violation the pre-write check could not see.
        self.assertEqual(len(insert_calls), 1)


if __name__ == "__main__":
    unittest.main()
