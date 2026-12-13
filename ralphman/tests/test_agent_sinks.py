#!/usr/bin/env python3
"""Unit tests for the review-pipeline event sink (ralphman/agent/sinks.py).

Run with:  python -m unittest ralphman.tests.test_agent_sinks -v
"""

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "migrations"))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from tools.test_db import journal_mode_of  # noqa: E402

# Import the migrations package the same way sinks.py does, so both refer
# to the same module object (and the same schema registry). Importing the
# package also imports board_migrations, registering its schemas.
try:
    from ralphman import migrations
except ImportError:  # running with ralphman/ itself on sys.path
    import migrations

import board_migrations  # noqa: E402,F401  (registers the schemas)
from agent.sinks import PipelineEventSink  # noqa: E402
from board import BoardStore  # noqa: E402


class JournalModeSeamTest(unittest.TestCase):
    """The ``journal_mode`` seam on ``PipelineEventSink`` is test-only.

    The production default (no argument) must keep WAL everywhere;
    an explicit value (e.g. ``"OFF"``) is the throwaway-database seam
    used by the API test modules.
    """

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-sinks-seam-test-")
        self.board_path = os.path.join(self.tmpdir, "board.db")

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _journal_mode(self, db_path):
        # Reader-mode inspection: must not touch the file's mode.
        return journal_mode_of(db_path)

    def _make_run(self, store):
        feature = store.create_feature("Feature")
        return store.create_pipeline_run(feature["id"], 1)

    def test_default_is_wal(self):
        # Production default: no journal_mode argument at all. The
        # migration connect happens at construction; the write and read
        # connections happen on emit()/events().
        store = BoardStore(self.board_path)
        run_id = self._make_run(store)
        sink = PipelineEventSink(self.board_path, run_id)
        self.assertEqual(self._journal_mode(self.board_path).lower(),
                         "wal")
        sink.emit(1, "message", None, {"text": "hello"}, 1.0)
        self.assertEqual(self._journal_mode(self.board_path).lower(),
                         "wal")
        self.assertEqual(len(sink.events()), 1)

    def test_explicit_off_is_not_wal(self):
        store = BoardStore(self.board_path, journal_mode="OFF")
        run_id = self._make_run(store)
        sink = PipelineEventSink(self.board_path, run_id,
                                 journal_mode="OFF")
        # journal_mode is a durable property of the file: once the
        # last connection closes, a non-WAL database reverts to
        # "delete". What matters is that it is not WAL (no
        # -wal/-shm sidecars).
        self.assertNotEqual(self._journal_mode(self.board_path).lower(),
                            "wal")
        sink.emit(1, "message", None, {"text": "hello"}, 1.0)
        self.assertEqual(len(sink.events()), 1)
        self.assertFalse(os.path.exists(self.board_path + "-wal"))
        self.assertFalse(os.path.exists(self.board_path + "-shm"))


if __name__ == "__main__":
    unittest.main()