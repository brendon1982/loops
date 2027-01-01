#!/usr/bin/env python3
"""Derivation and relocation behaviour of ``paths.RUNS_DIR``.

The ``.ralph`` export tree (goal-log exports consumed by the Logs
view) is data-derived: ``configure()`` recomputes it under the current
data dir (decision 10). These tests prove the derivation, that the
Logs-view helpers (``goals_api.list_runs`` / ``read_run``) work after
``configure()`` with a relocated data dir, and the documented
migration behaviour: an old workspace-root ``.ralph`` tree is left
alone (the move procedure relocates it explicitly; there is no
read-side fallback).

Run with:  python -m unittest ralphman.tests.server.test_runs_dir_derivation -v
"""

import json
import os
import shutil
import tempfile
import unittest

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# The tree root hosts the shared helper modules; the per-file
# discover run only puts this subfolder on sys.path.
from server_helpers import (  # noqa: F401
    goals_api,
    paths,
)
from db_template import PathsTemplateMixin  # noqa: E402

#: Mutable paths state the derivation tests touch; snapshotted and
#: restored per test (the template harness leaves the consumer owning
#: ``self._orig``, same pattern as the board-API test bases).
_ORIG_ATTRS = ("RUNS_DIR", "DATA_DIR", "ROOT_DIR", "APP_DIR",
               "INSTANCE", "chat_store", "BOARD_DB_FILE",
               "settings_store")


def _make_run(runs_root: str, run_id: str, iterations=(1,)) -> str:
    """Create a run folder with one JSONL file per iteration."""
    run_dir = os.path.join(runs_root, run_id)
    os.makedirs(run_dir, exist_ok=True)
    for n in iterations:
        with open(os.path.join(run_dir, "iter-%02d.jsonl" % n), "w",
                  encoding="utf-8") as fh:
            fh.write(json.dumps(
                {"event": "assistant", "step": 1, "content": "x"}) + "\n")
    return run_dir


class RunsDirDerivationTest(PathsTemplateMixin, unittest.TestCase):
    """RUNS_DIR derives from the data dir and follows configure()."""

    def setUp(self):
        super().setUp()
        self.tmpdir = tempfile.mkdtemp()
        self._orig = {name: getattr(paths, name) for name in _ORIG_ATTRS}

    def tearDown(self):
        if paths.chat_store is not None:
            paths.chat_store.close()
        for name, value in self._orig.items():
            setattr(paths, name, value)
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_import_time_default_derives_from_data_dir(self):
        # The import-time constant (no configure() yet) must already
        # hang off DATA_DIR, not ROOT_DIR: merely importing paths must
        # never point the export tree at the source checkout.
        self.assertEqual(os.path.dirname(paths.RUNS_DIR), paths.DATA_DIR)

    def test_relocated_data_dir_moves_runs_dir(self):
        # The Logs view keeps working after configure() with a relocated
        # data dir: exports land in the new tree and list_runs/read_run
        # read from it.
        data_dir = os.path.join(self.tmpdir, "data")
        self.configure_paths(paths, root=self.tmpdir, data_dir=data_dir)
        self.assertEqual(paths.RUNS_DIR, os.path.join(data_dir, ".ralph"))
        # configure() materializes the tree, so listing works even
        # before the exporter's first pass.
        self.assertTrue(os.path.isdir(paths.RUNS_DIR))
        self.assertEqual(goals_api.list_runs(), [])
        _make_run(paths.RUNS_DIR, "20261218-000000-000000")
        listed = goals_api.list_runs()
        self.assertEqual([r["id"] for r in listed],
                         ["20261218-000000-000000"])
        run = goals_api.read_run("20261218-000000-000000")
        self.assertEqual(run["iterations"], [1])

    def test_old_workspace_root_tree_is_left_alone(self):
        # Documented migration behaviour: an old ``<root>/.ralph`` tree
        # is NOT resolved at read time (no read-side fallback to the
        # source checkout). The move procedure relocates it explicitly;
        # until then the new tree is simply empty and the old tree sits
        # untouched next to the checkout.
        legacy_tree = os.path.join(self.tmpdir, ".ralph")
        _make_run(legacy_tree, "20260101-000000-000000")
        data_dir = os.path.join(self.tmpdir, "data")
        self.configure_paths(paths, root=self.tmpdir, data_dir=data_dir)
        self.assertEqual(paths.RUNS_DIR, os.path.join(data_dir, ".ralph"))
        # The relocated view sees no runs from the legacy tree...
        self.assertEqual(goals_api.list_runs(), [])
        # ...and the read path never writes into the legacy tree.
        self.assertEqual(os.listdir(legacy_tree),
                         ["20260101-000000-000000"])


class RunsDirReconfigureTest(unittest.TestCase):
    """A second configure() re-points RUNS_DIR at the new data dir."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self._orig = {name: getattr(paths, name) for name in _ORIG_ATTRS}

    def tearDown(self):
        if paths.chat_store is not None:
            paths.chat_store.close()
        for name, value in self._orig.items():
            setattr(paths, name, value)
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_runs_dir_follows_each_configure_and_is_materialized(self):
        # Every configure() call repoints RUNS_DIR at the current data
        # dir and creates the tree, so the Logs view always has a root
        # to list even before the exporter's first pass. (A plain
        # configure() here is deliberate: the re-point is the behaviour
        # under test; no board store is built by configure().)
        first = os.path.join(self.tmpdir, "data-a")
        paths.configure(data_dir=first)
        self.assertEqual(paths.RUNS_DIR, os.path.join(first, ".ralph"))
        self.assertTrue(os.path.isdir(paths.RUNS_DIR))
        second = os.path.join(self.tmpdir, "data-b")
        paths.configure(data_dir=second)
        self.assertEqual(paths.RUNS_DIR, os.path.join(second, ".ralph"))
        self.assertTrue(os.path.isdir(paths.RUNS_DIR))


if __name__ == "__main__":
    unittest.main()
