#!/usr/bin/env python3
"""Workspace-resolution tests for :mod:`ralphman.subagent.worker`.

The subagent spawn tool's MANDATORY ``workspace`` argument is persisted
on the run record; these tests cover how the worker (and the recovery
scan) resolve it:

* the RUN's stored workspace wins over the chat's ``scoped_root``
  (the per-spawn scope never inherits);
* a legacy row (no stored value — NULL from before the workspace
  column) walks the legacy chain: the chat's scoped root, else the
  server default ``paths.ROOT_DIR``;
* a stored scope that no longer exists at execution time FAILS the run
  with a diagnostic — never a silent fallback to the chat's scope or
  ``paths.ROOT_DIR``;
* recovery resolves the same workspace as a fresh job.

Extracted from ``test_subagent_worker.py`` (shared boot fixture in
``subagent_worker_helpers.py``); the sequential-contract, cancellation,
and settings tests stay in that module. Fake run function only — no
network, no real data dir.

Run with:  python ralphman/tests/subagent/test_subagent_worker_workspace.py
"""

import os
import sys
import unittest
from unittest import mock

_HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_HERE, ".."))
sys.path.insert(0, os.path.join(_HERE, "..", "migrations"))
sys.path.insert(0, os.path.join(_HERE, "..", "ralphman"))
# The tree root hosts the shared helper modules
# (subagent_worker_helpers).
sys.path.insert(0, _HERE)

from ralphman.shared import network_guard  # noqa: E402


def setUpModule():
    """Install the fail-fast network guard (AGENTS.md requirement)."""
    network_guard.setUpModule()


def tearDownModule():
    """Restore the real ``socket.create_connection``."""
    network_guard.tearDownModule()

import ralphman.paths  # noqa: E402
paths = ralphman.paths  # noqa: F811
from subagent_worker_helpers import SubagentWorkerFixtureMixin  # noqa: E402
from ralphman.subagent.worker import SubagentWorker  # noqa: E402


class SubagentWorkerWorkspaceTest(SubagentWorkerFixtureMixin,
                                  unittest.TestCase):
    """The worker's stored-first workspace resolution (and the
    recovery scan's matching preference)."""

    # -- helpers -------------------------------------------------------------

    def new_run_with_workspace(self, workspace, brief="Do the thing."):
        """A run record carrying a stored workspace scope."""
        return self.store.create_subagent_run(
            self.chat_id, brief, workspace=workspace)

    def _spy_run(self, worker, run):
        """Run one job through a spying ``run_subagent`` (the import is
        function-local in ``_execute_job``, so the patched attribute is
        the one it calls); returns the kwargs it received."""
        seen = {}
        import ralphman.subagent.runner as runner_module
        original = runner_module.run_subagent

        def spy(store, run_id, **kwargs):
            seen["run_id"] = run_id
            seen.update(kwargs)

        runner_module.run_subagent = spy
        try:
            worker._execute_job(run)
        finally:
            runner_module.run_subagent = original
        return seen

    # -- the stored scope wins --------------------------------------------------

    def test_execute_job_stored_workspace_wins_over_scoped_root(self):
        """The RUN's stored workspace is the scope: it wins over the
        chat's scoped root (the per-spawn scope never inherits)."""
        stored = os.path.join(self.tmpdir, "stored-scope")
        os.makedirs(stored, exist_ok=True)
        run = self.new_run_with_workspace(stored)
        self.store.set_scoped_root(self.chat_id, self.tmpdir)
        worker = SubagentWorker(self.store, event_log=self.log,
                                settings=None)
        seen = self._spy_run(worker, run)
        self.assertEqual(seen["workspace"], stored)
        self.assertEqual(seen["run_id"], run["id"])

    def test_execute_job_legacy_run_falls_back_to_scoped_root(self):
        """A legacy run (no stored workspace — NULL from before the
        column) walks the legacy chain: the chat's scoped root."""
        run = self.new_run(workspace=None)
        self.store.set_scoped_root(self.chat_id, self.tmpdir)
        worker = SubagentWorker(self.store, event_log=self.log,
                                settings=None)
        seen = self._spy_run(worker, run)
        self.assertEqual(seen["workspace"], self.tmpdir)
        self.assertEqual(seen["run_id"], run["id"])

    def test_execute_job_legacy_run_falls_back_to_server_root_dir(self):
        """A legacy run on a chat without a scoped root runs against the
        server default ``paths.ROOT_DIR`` — never ``None`` (the file
        tools do ``workspace / path``; ``run_command`` spawns with that
        cwd)."""
        run = self.new_run(workspace=None)
        worker = SubagentWorker(self.store, event_log=self.log,
                                settings=None)
        fake_root = os.path.join(self.tmpdir, "fake-root")
        os.makedirs(fake_root, exist_ok=True)
        with mock.patch.object(paths, "ROOT_DIR", fake_root):
            seen = self._spy_run(worker, run)
        self.assertEqual(seen["workspace"], fake_root)

    def test_execute_job_dead_stored_workspace_fails_the_run(self):
        """A stored scope that no longer exists at execution time fails
        the run with a diagnostic — never a silent fallback to the
        chat's scope or ``paths.ROOT_DIR``."""
        dead = os.path.join(self.tmpdir, "dead-scope")
        run = self.new_run_with_workspace(dead)
        self.store.set_scoped_root(self.chat_id, self.tmpdir)
        worker = SubagentWorker(self.store, event_log=self.log,
                                settings=None)
        seen = self._spy_run(worker, run)
        self.assertNotIn("workspace", seen)
        stored_run = self.store.get_subagent_run(run["id"])
        self.assertEqual(stored_run["status"], "failed")
        self.assertIn(dead, stored_run["error"] or "")

    # -- recovery resolution ----------------------------------------------------

    def test_recovery_workspace_prefers_the_stored_scope(self):
        """Recovery resolves the run's stored workspace when set — the
        same preference as a fresh job."""
        stored = os.path.join(self.tmpdir, "stored-scope")
        os.makedirs(stored, exist_ok=True)
        run = self.new_run_with_workspace(stored)
        worker = SubagentWorker(self.store, event_log=self.log,
                                settings=None)
        self.store.set_scoped_root(self.chat_id, self.tmpdir)
        self.assertEqual(worker._recovery_workspace(run), stored)

    def test_recovery_workspace_dead_stored_scope_is_none(self):
        """A dead stored scope returns ``None`` — recovery never
        re-scopes the run to the chat's scope or ROOT_DIR."""
        run = self.new_run_with_workspace(
            os.path.join(self.tmpdir, "dead-scope"))
        worker = SubagentWorker(self.store, event_log=self.log,
                                settings=None)
        self.store.set_scoped_root(self.chat_id, self.tmpdir)
        self.assertIsNone(worker._recovery_workspace(run))

    def test_recovery_workspace_matches_job_resolution(self):
        """Recovery resolves the same workspace as a fresh job: scoped
        root when set, else ``paths.ROOT_DIR`` (the legacy chain for
        rows with no stored scope)."""
        run = self.new_run(workspace=None)
        worker = SubagentWorker(self.store, event_log=self.log,
                                settings=None)
        self.store.set_scoped_root(self.chat_id, self.tmpdir)
        self.assertEqual(worker._recovery_workspace(run), self.tmpdir)
        self.store.set_scoped_root(self.chat_id, None)
        fake_root = os.path.join(self.tmpdir, "fake-root")
        os.makedirs(fake_root, exist_ok=True)
        with mock.patch.object(paths, "ROOT_DIR", fake_root):
            self.assertEqual(worker._recovery_workspace(run), fake_root)


if __name__ == "__main__":
    unittest.main()
