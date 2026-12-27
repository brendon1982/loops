#!/usr/bin/env python3
"""The one place test databases are opened.

Rule: tests open throwaway databases only through this helper or the
template harnesses (``ralphman/tests/db_template.py``,
``tools/support/db_template.py``); raw ``sqlite3.connect`` in test files is not
allowed (enforced by ``tools/tests/test_no_raw_connect.py``). Production code
never imports this module.

The helper mirrors :mod:`tools.sqlite_conn` (the production factory)
but defaults for test ergonomics:

* ``journal_mode="OFF"`` — throwaway databases skip the WAL
  close-time checkpoint (and the ``-wal``/``-shm`` file churn); the
  established test seam (see ``tools/sqlite_conn.py``). Tests that
  exercise concurrent access or journal-mode behaviour pass an
  explicit ``journal_mode`` instead.
* ``sqlite3.Row`` row factory — rows are accessed by column name.
* A short busy timeout — a lock in a test almost always means a bug,
  and failing fast beats waiting out the production 30s.

``inspect_connect`` opens a connection for inspection/assertion
queries; ``connection`` is the context-manager variant (commit on
success, rollback on exception, always close) for the call sites that
write. Both route through ``tools.sqlite_conn.connect`` with the test
seam, so the production factory stays untouched.

:func:`journal_mode_of` reads a database's journal mode without
changing it: the factory's ``journal_mode`` seam is not read-only (a
writer connection sets the mode it is given, flipping the file), so
journal-mode assertions go through the factory's ``reader`` mode,
which sets no journal-mode pragma at all.

Import surface: stdlib only, importable with just the repo root on
``sys.path`` — the same discipline as ``tools/support/db_template.py``.
"""

from __future__ import annotations

import contextlib
import sqlite3
import unittest

from tools import sqlite_conn

#: Default busy timeout for throwaway test databases (seconds). Short
#: on purpose: contention in a test is a bug, not a workload.
DEFAULT_TIMEOUT = 5.0


def inspect_connect(path, *, row_factory=True, timeout=DEFAULT_TIMEOUT,
                    journal_mode="OFF", **kwargs) -> sqlite3.Connection:
    """Open a throwaway test database for inspection/assertion queries.

    The caller owns the connection (close it when done); use
    :func:`connection` when commit/rollback/close discipline is wanted.
    ``journal_mode`` defaults to ``"OFF"`` (the throwaway-database
    seam); pass ``None`` to keep the production WAL default for tests
    that exercise concurrent access or journal-mode behaviour.
    """
    return sqlite_conn.connect(path, timeout=timeout,
                               row_factory=row_factory,
                               journal_mode=journal_mode, **kwargs)


@contextlib.contextmanager
def connection(path, *, row_factory=True, timeout=DEFAULT_TIMEOUT,
               journal_mode="OFF", **kwargs):
    """Context manager yielding a test connection with commit/close discipline.

    Mirrors :func:`tools.sqlite_conn.connection` (commit on success,
    rollback on exception, always close) with the same test-ergonomic
    defaults as :func:`inspect_connect`.
    """
    conn = inspect_connect(path, row_factory=row_factory, timeout=timeout,
                           journal_mode=journal_mode, **kwargs)
    try:
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def journal_mode_of(path) -> str:
    """Return the database's current journal mode, without changing it.

    Opens a ``reader``-mode connection: the factory sets no journal-mode
    pragma in reader mode, so the file's mode is reported as-is. (The
    ``journal_mode`` seam on writer connections is NOT read-only — a
    writer sets the mode it is given, flipping the file — so seam tests
    must not inspect through :func:`inspect_connect`.)
    """
    conn = sqlite_conn.connect(path, mode="reader")
    try:
        return conn.execute("PRAGMA journal_mode").fetchone()[0]
    finally:
        conn.close()


__all__ = [
    "DEFAULT_TIMEOUT",
    "connection",
    "inspect_connect",
    "journal_mode_of",
]


class HelperTest(unittest.TestCase):
    """Self-test for the helper (also run by the tools suite)."""

    def test_inspect_connect_defaults(self):
        import os
        import shutil
        import tempfile
        tmpdir = tempfile.mkdtemp(prefix="test-db-helper-")
        try:
            path = os.path.join(tmpdir, "t.db")
            conn = inspect_connect(path)
            try:
                conn.execute("CREATE TABLE t (x)")
                conn.commit()
                # journal_mode=OFF reports "off" (not "delete").
                self.assertEqual(conn.execute("PRAGMA journal_mode")
                                 .fetchone()[0].lower(), "off")
                conn.execute("INSERT INTO t VALUES (1)")
                conn.commit()
                self.assertEqual(conn.execute("SELECT x FROM t")
                                 .fetchone()["x"], 1)
            finally:
                conn.close()
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    def test_journal_mode_of_does_not_change_the_mode(self):
        import os
        import shutil
        import tempfile
        tmpdir = tempfile.mkdtemp(prefix="test-db-helper-")
        try:
            path = os.path.join(tmpdir, "t.db")
            # A writer connection with the test seam leaves the file
            # non-WAL. (At the file level, OFF is the legacy rollback
            # journal: the header stays 1,1 and a fresh connection
            # reports "delete" — the "off" report is per-connection
            # state, not a file property.)
            with connection(path, journal_mode="OFF") as conn:
                conn.execute("CREATE TABLE t (x)")
            # Reader-mode inspection reports the file's mode as-is and
            # does not flip it (reading twice proves no side effect).
            self.assertEqual(journal_mode_of(path).lower(), "delete")
            self.assertEqual(journal_mode_of(path).lower(), "delete")
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    def test_connection_context_manager(self):
        import os
        import shutil
        import tempfile
        tmpdir = tempfile.mkdtemp(prefix="test-db-helper-")
        try:
            path = os.path.join(tmpdir, "t.db")
            with connection(path) as conn:
                conn.execute("CREATE TABLE t (x)")
                conn.execute("INSERT INTO t VALUES (1)")
            with inspect_connect(path) as conn:
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM t")
                                 .fetchone()[0], 1)
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
