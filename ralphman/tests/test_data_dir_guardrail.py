#!/usr/bin/env python3
"""Guardrail: no test may touch the real data directory.

The production data directory (``ralphman/data/``: ``chats.db``,
``board.db``, ``settings.json``, pid/log files) must never be read or
written by the test suite. A test run that leaks into it interferes
with the running server (SQLite I/O errors on the shared database
files, consumer threads killed, chat renames silently lost).

Mechanism: **snapshot, don't trust** — the full inventory of the real
data directory (names, sizes, mtimes, recursive for subdirectories) is
captured at module import time, before any test reconfigures
``paths``. Every test in this module then asserts the inventory is
unchanged. A leak (a bare ``paths.configure()``, a lazily constructed
default ``EventLog`` over the real ``board.db``, a stray store) shows
up as a changed size/mtime or a new file and fails the suite.

Also covers the shared snapshot helper (``paths_snapshot.py``): a test
that mutates an attribute the per-module tuples used to omit
(``SERVER_LOG``, ``BOARD_DB_FILE``, ``board_store``, ...) and asserts
``restore_paths`` puts it back.

Run with:  python -m unittest ralphman.tests.test_data_dir_guardrail -v
"""

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import paths  # noqa: E402
from paths_snapshot import PATH_ATTRS, restore_paths, snapshot_paths  # noqa: E402

#: The real data directory, captured at import time before any test
#: reconfigures ``paths``. This is the directory the guardrail protects.
REAL_DATA_DIR = paths.DATA_DIR


def _inventory(root):
    """Map every path under ``root`` to ``(size, mtime_ns)``.

    Recursive so a stray write into ``data/chats/`` or ``data/goals/``
    is caught too. Missing files/directories are recorded as ``None``
    so a deletion is a change as well.
    """
    inv = {}
    for dirpath, dirnames, filenames in os.walk(root):
        for name in dirnames + filenames:
            full = os.path.join(dirpath, name)
            try:
                st = os.stat(full)
                inv[full] = (st.st_size, st.st_mtime_ns)
            except OSError:
                inv[full] = None
    return inv


#: Snapshot taken at import time — before any test can reconfigure
#: ``paths``. Every test asserts this inventory is unchanged.
REAL_DATA_INVENTORY = _inventory(REAL_DATA_DIR)


class DataDirGuardrailTest(unittest.TestCase):
    """The real data directory must be untouched by every test."""

    def test_real_data_dir_unchanged(self):
        current = _inventory(REAL_DATA_DIR)
        added = sorted(set(current) - set(REAL_DATA_INVENTORY))
        removed = sorted(set(REAL_DATA_INVENTORY) - set(current))
        changed = sorted(
            p for p in set(current) & set(REAL_DATA_INVENTORY)
            if current[p] != REAL_DATA_INVENTORY[p])
        self.assertEqual(
            (added, removed, changed), ([], [], []),
            "the test suite touched the real data directory %s: "
            "added=%s removed=%s changed=%s"
            % (REAL_DATA_DIR, added, removed, changed))


class PathsSnapshotCoverageTest(unittest.TestCase):
    """``paths_snapshot`` must restore every mutable attribute.

    The per-module ``_PATH_ATTRS`` tuples used to omit attributes
    ``configure()`` mutates (``SERVER_LOG``, ``BOARD_DB_FILE``,
    ``board_store``, ``coordinator``, ``log_exporter``,
    ``pipeline_consumer``, ``watch_dispatcher``, ``chat_consumer``).
    A test that mutates one of those and restores only its own
    snapshot leaked the mutation into the next test.
    """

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