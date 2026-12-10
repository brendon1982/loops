"""Regression tests for the shared SQLite connection factory.

Covers the goal's acceptance criteria:

* the board, chat catalogue, and a goal database opened through the
  factory come back in WAL mode (``PRAGMA journal_mode`` returns ``wal``);
* a ``readonly`` connection cannot write (the write fails at the
  connection level, not just at a parser);
* the :func:`tools.sqlite_conn.connection` context manager closes the
  connection on both the success and the exception path.

Run with:  python -m unittest tools.test_sqlite_conn -v
"""

from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools import sqlite_conn  # noqa: E402

# Import the migrations package the same way board.py does, so both refer
# to the same module object (and the same schema registry). Importing the
# package also imports board_migrations and chat_migrations, registering
# their schemas.
try:
    from ralphman import migrations
except ImportError:  # running with ralphman/ itself on sys.path
    import migrations

from ralphman.migrations import board_migrations, chat_migrations  # noqa: E402,F401


class WriterModeTest(unittest.TestCase):
    """A writer connection sets WAL + synchronous=NORMAL."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp.name, "test.db")

    def tearDown(self):
        self.temp.cleanup()

    def _journal_mode(self, conn):
        return conn.execute("PRAGMA journal_mode").fetchone()[0]

    def test_writer_sets_wal(self):
        conn = sqlite_conn.connect(self.db_path, mode="writer")
        try:
            self.assertEqual(self._journal_mode(conn).lower(), "wal")
            self.assertEqual(
                conn.execute("PRAGMA synchronous").fetchone()[0], 1)
        finally:
            conn.close()

    def test_reader_inherits_wal(self):
        writer = sqlite_conn.connect(self.db_path, mode="writer")
        try:
            reader = sqlite_conn.connect(self.db_path, mode="reader")
            try:
                self.assertEqual(self._journal_mode(reader).lower(), "wal")
            finally:
                reader.close()
        finally:
            writer.close()

    def test_row_factory_default(self):
        conn = sqlite_conn.connect(self.db_path)
        try:
            self.assertIs(conn.row_factory, sqlite3.Row)
        finally:
            conn.close()

    def test_invalid_mode_rejected(self):
        with self.assertRaises(ValueError):
            sqlite_conn.connect(self.db_path, mode="nonsense")


class JournalModeSeamTest(unittest.TestCase):
    """The ``journal_mode`` test-only seam overrides WAL when requested.

    The default (``None``) must keep the production behaviour (WAL);
    an explicit value replaces the WAL pragma so throwaway test
    databases skip the WAL close-time checkpoint.
    """

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp.name, "seam.db")

    def tearDown(self):
        self.temp.cleanup()

    def _journal_mode(self, conn):
        return conn.execute("PRAGMA journal_mode").fetchone()[0]

    def test_explicit_off_skips_wal(self):
        conn = sqlite_conn.connect(self.db_path, mode="writer",
                                   journal_mode="OFF")
        try:
            self.assertEqual(self._journal_mode(conn).lower(), "off")
        finally:
            conn.close()
        # No WAL sidecar files: closing the last connection to a WAL
        # database is what triggers the checkpoint + file deletion tax.
        self.assertFalse(os.path.exists(self.db_path + "-wal"))
        self.assertFalse(os.path.exists(self.db_path + "-shm"))

    def test_default_is_none_and_still_wal(self):
        # Production default: no journal_mode argument at all.
        conn = sqlite_conn.connect(self.db_path, mode="writer")
        try:
            self.assertEqual(self._journal_mode(conn).lower(), "wal")
        finally:
            conn.close()

    def test_connection_context_manager_forwards_journal_mode(self):
        with sqlite_conn.connection(self.db_path,
                                    journal_mode="OFF") as conn:
            self.assertEqual(self._journal_mode(conn).lower(), "off")
            conn.execute("CREATE TABLE t (x INTEGER)")
        self.assertFalse(os.path.exists(self.db_path + "-wal"))
        self.assertFalse(os.path.exists(self.db_path + "-shm"))


class BoardDatabaseTest(unittest.TestCase):
    """The board database opened through the factory is in WAL mode."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.board_path = os.path.join(self.temp.name, "board.db")
        conn = migrations.connect(self.board_path)
        try:
            migrations.get_schema("board").migrate(conn)
        finally:
            conn.close()

    def tearDown(self):
        self.temp.cleanup()

    def test_board_is_wal(self):
        conn = sqlite_conn.connect(self.board_path, mode="writer")
        try:
            mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
            self.assertEqual(mode.lower(), "wal")
        finally:
            conn.close()


class ChatCatalogueDatabaseTest(unittest.TestCase):
    """The chat catalogue opened through the factory is in WAL mode."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.catalogue_path = os.path.join(self.temp.name, "chats.db")
        conn = migrations.connect(self.catalogue_path)
        try:
            migrations.get_schema("chats").migrate(conn)
        finally:
            conn.close()

    def tearDown(self):
        self.temp.cleanup()

    def test_catalogue_is_wal(self):
        conn = sqlite_conn.connect(self.catalogue_path, mode="writer")
        try:
            mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
            self.assertEqual(mode.lower(), "wal")
        finally:
            conn.close()


class GoalDatabaseTest(unittest.TestCase):
    """A goal database opened through the factory is in WAL mode."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.goal_path = os.path.join(self.temp.name, "goal-1.db")
        conn = migrations.connect(self.goal_path)
        try:
            migrations.get_schema("goal").migrate(conn)
        finally:
            conn.close()

    def tearDown(self):
        self.temp.cleanup()

    def test_goal_db_is_wal(self):
        conn = sqlite_conn.connect(self.goal_path, mode="writer")
        try:
            mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
            self.assertEqual(mode.lower(), "wal")
        finally:
            conn.close()


class ReadOnlyModeTest(unittest.TestCase):
    """A readonly connection cannot write, at the connection level."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp.name, "ro.db")
        conn = sqlite_conn.connect(self.db_path, mode="writer")
        try:
            conn.execute("CREATE TABLE t (x INTEGER)")
            conn.execute("INSERT INTO t VALUES (1)")
            conn.commit()
        finally:
            conn.close()

    def tearDown(self):
        self.temp.cleanup()

    def test_readonly_cannot_write(self):
        conn = sqlite_conn.connect(self.db_path, mode="readonly")
        try:
            row = conn.execute("SELECT x FROM t").fetchone()
            self.assertEqual(row[0], 1)
            with self.assertRaises(sqlite3.OperationalError):
                conn.execute("INSERT INTO t VALUES (2)")
        finally:
            conn.close()

    def test_readonly_missing_file_is_error(self):
        missing = os.path.join(self.temp.name, "nope.db")
        with self.assertRaises(sqlite3.OperationalError):
            sqlite_conn.connect(missing, mode="readonly")


class ConnectionContextManagerTest(unittest.TestCase):
    """The context manager commits, rolls back, and always closes."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp.name, "ctx.db")

    def tearDown(self):
        self.temp.cleanup()

    def test_closes_on_success(self):
        with sqlite_conn.connection(self.db_path) as conn:
            conn.execute("CREATE TABLE t (x INTEGER)")
            conn.execute("INSERT INTO t VALUES (1)")
        # The connection is closed: further use raises ProgrammingError.
        with self.assertRaises(sqlite3.ProgrammingError):
            conn.execute("SELECT 1")
        # The commit happened: a fresh connection sees the row.
        check = sqlite_conn.connect(self.db_path, mode="reader")
        try:
            self.assertEqual(
                check.execute("SELECT COUNT(*) FROM t").fetchone()[0], 1)
        finally:
            check.close()

    def test_closes_on_exception(self):
        setup = sqlite_conn.connect(self.db_path)
        try:
            setup.execute("CREATE TABLE t (x INTEGER)")
            setup.commit()
        finally:
            setup.close()
        with self.assertRaises(RuntimeError):
            with sqlite_conn.connection(self.db_path) as conn:
                conn.execute("INSERT INTO t VALUES (1)")
                raise RuntimeError("boom")
        with self.assertRaises(sqlite3.ProgrammingError):
            conn.execute("SELECT 1")
        # The rollback happened: the table exists but is empty.
        check = sqlite_conn.connect(self.db_path, mode="reader")
        try:
            count = check.execute("SELECT COUNT(*) FROM t").fetchone()[0]
            self.assertEqual(count, 0)
        finally:
            check.close()


if __name__ == "__main__":
    unittest.main()
