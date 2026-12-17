#!/usr/bin/env python3
"""Meta-tests for the shared ``paths`` snapshot helper and the sandbox fix.

These tests guard the mechanisms that keep the test suite out of the
real data directory (``ralphman/data/``):

* ``paths_snapshot.PATH_ATTRS`` must cover every attribute
  ``paths.configure()`` mutates, and ``restore_paths`` must put every
  mutated attribute back. The per-module ``_PATH_ATTRS`` tuples used to
  omit attributes (``SERVER_LOG``, ``BOARD_DB_FILE``, ``board_store``,
  ``coordinator``, ``log_exporter``, ``pipeline_consumer``,
  ``watch_dispatcher``, ``chat_consumer``); a test that mutated one of
  those and restored only its own snapshot leaked the mutation into the
  next test.
* A bare ``paths.configure()`` must resolve its "production defaults"
  inside a sandbox when ``paths.APP_DIR`` is monkeypatched to a temp
  dir — the fix mirrored in ``test_server_configure.py``. Even a bare
  ``configure()`` then cannot construct stores over the real databases.

The suite-wide "no test touches the real data directory" invariant is
standing guidance in ``AGENTS.md`` (Test discipline), not a tripwire
module: the parallel runner isolates test modules into separate
processes, so a single-module snapshot guard cannot observe other
modules' writes.

Run with:  python -m unittest ralphman.tests.test_paths_snapshot -v
"""

# Template-harness classification (see db_template.py):
# This module is left un-templated. Its subject is ``paths.configure()``
# itself: the snapshot helper tests assert that ``PATH_ATTRS`` covers
# every attribute configure() mutates and that ``restore_paths`` puts
# them back, and the sandbox test asserts that a bare ``configure()``
# with a monkeypatched ``APP_DIR`` resolves its defaults inside the
# temp dir rather than touching the real databases. The coverage tests
# never configure at all. Converting any of these scenarios to
# ``PathsTemplateMixin`` would run the template instead of the very
# mutation semantics under test, so no test here can be templated.

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Per-module guards (network + chat-store flush), installed below.
from shared import chat_store_guard, network_guard  # noqa: E402


def setUpModule():
    """Install both per-module guards (network + chat-store flush)."""
    network_guard.setUpModule()
    chat_store_guard.setUpModule()


def tearDownModule():
    """Uninstall both per-module guards; the store guard reports leaks."""
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()


import paths  # noqa: E402
from paths_snapshot import PATH_ATTRS, restore_paths, snapshot_paths  # noqa: E402


class PathsSnapshotCoverageTest(unittest.TestCase):
    """``paths_snapshot`` must restore every mutable attribute."""

    def test_path_attrs_cover_the_known_leaky_attributes(self):
        for name in ("SERVER_LOG", "BOARD_DB_FILE", "DATA_DIR",
                     "CHAT_DB_FILE", "chat_store", "board_store",
                     "coordinator", "log_exporter", "pipeline_consumer",
                     "watch_dispatcher", "chat_consumer"):
            self.assertIn(name, PATH_ATTRS,
                          "PATH_ATTRS omits %s — a test restoring only "
                          "its snapshot would leak it" % name)

    def test_restore_paths_restores_un_snapshotted_attributes(self):
        """Mutate attributes the old tuples omitted; assert restoration.

        The mutation is a plain ``setattr`` on the module (no store
        construction, no file I/O), so the test itself cannot touch
        the real data directory.
        """
        saved = snapshot_paths()
        sentinel = object()
        try:
            for name in ("SERVER_LOG", "BOARD_DB_FILE", "board_store",
                         "coordinator", "log_exporter",
                         "pipeline_consumer", "watch_dispatcher",
                         "chat_consumer"):
                setattr(paths, name, sentinel)
            # A snapshot taken *after* the mutation captures the
            # sentinel; restoring the pre-mutation capture must put
            # every original value back.
            for name in ("SERVER_LOG", "BOARD_DB_FILE", "board_store",
                         "coordinator", "log_exporter",
                         "pipeline_consumer", "watch_dispatcher",
                         "chat_consumer"):
                self.assertIs(getattr(paths, name), sentinel)
        finally:
            restore_paths(saved)
        for name in ("SERVER_LOG", "BOARD_DB_FILE", "board_store",
                     "coordinator", "log_exporter", "pipeline_consumer",
                     "watch_dispatcher", "chat_consumer"):
            self.assertIsNot(getattr(paths, name), sentinel,
                             "restore_paths failed to restore %s" % name)


class SandboxConfigureTest(unittest.TestCase):
    """A bare ``configure()`` must resolve defaults inside a sandbox.

    Mirrors the fix in ``test_server_configure.py``: monkeypatching
    ``paths.APP_DIR`` to a temp dir makes the "production defaults"
    resolve inside the sandbox, so even a bare ``configure()`` cannot
    construct stores over the real databases.
    """

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self._saved = snapshot_paths()
        self._orig_app_dir = paths.APP_DIR

    def tearDown(self):
        paths.APP_DIR = self._orig_app_dir
        if paths.chat_store is not None:
            paths.chat_store.close()
        restore_paths(self._saved)
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_bare_configure_with_sandboxed_app_dir_stays_in_sandbox(self):
        paths.APP_DIR = self.tmpdir
        paths.configure()
        try:
            self.assertTrue(
                os.path.realpath(paths.DATA_DIR).startswith(
                    os.path.realpath(self.tmpdir)),
                "bare configure() escaped the sandbox: DATA_DIR=%s"
                % paths.DATA_DIR)
        finally:
            if paths.chat_store is not None:
                paths.chat_store.close()
                paths.chat_store = None
            paths.board_store = None


if __name__ == "__main__":
    unittest.main()
