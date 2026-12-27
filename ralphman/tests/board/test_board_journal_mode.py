#!/usr/bin/env python3
"""Tests for the test-only ``journal_mode`` seam on ``BoardStore``
(ralphman/board package).

Split out of the former ``test_board.py`` (goal: split by feature).

Run with:  python -m unittest ralphman.tests.board.test_board_journal_mode -v
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "..", "migrations"))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from tools.support.test_db import journal_mode_of  # noqa: E402

# Import the migrations package the same way board.py does, so both refer
# to the same module object (and the same schema registry). Importing the
# package also imports board_migrations, registering its schemas.
try:
    from ralphman import migrations
except ImportError:  # running with ralphman/ itself on sys.path
    import migrations

import board_migrations  # noqa: E402,F401  (registers the schemas)
from board import BoardStore  # noqa: E402


class JournalModeSeamTest(unittest.TestCase):
    """The ``journal_mode`` seam on ``BoardStore`` is test-only.

    The production default (no argument) must keep WAL everywhere;
    an explicit value (e.g. ``"OFF"``) is the throwaway-database seam
    used by the other test classes in this file.
    """

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-board-seam-test-")

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _journal_mode(self, board_path):
        # Reader-mode inspection: the connection must not touch the
        # file's journal mode (the test asserts on the store's).
        return journal_mode_of(board_path)

    def test_default_is_wal(self):
        # Production default: no journal_mode argument at all.
        board_path = os.path.join(self.tmpdir, "board.db")
        BoardStore(board_path)
        self.assertEqual(self._journal_mode(board_path).lower(), "wal")

    def test_explicit_off_is_not_wal(self):
        board_path = os.path.join(self.tmpdir, "board.db")
        BoardStore(board_path, journal_mode="OFF")
        # journal_mode is a durable property of the file: once the last
        # connection closes, a non-WAL database reverts to "delete".
        # What matters is that it is not WAL (no -wal/-shm sidecars).
        self.assertNotEqual(self._journal_mode(board_path).lower(), "wal")
        self.assertFalse(os.path.exists(board_path + "-wal"))
        self.assertFalse(os.path.exists(board_path + "-shm"))


if __name__ == "__main__":
    unittest.main()
