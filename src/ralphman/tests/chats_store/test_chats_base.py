#!/usr/bin/env python3
"""Base tests for the chat storage abstraction (ralphman/chats/base.py):
buffered catalogue writes (timer-thread flush) and the test-only
``journal_mode`` seam.

Split out of the former ``test_chats.py`` (goal: split by area).
Shared fixtures live in ``chats_helpers.py``.

Run with:  python -m unittest ralphman.tests.chats_store.test_chats_base -v
"""

import logging
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest

import sqlite3

# Per-module guards (network + chat-store flush), installed below.
# Shared test bootstrap: the sanctioned path setup.
from ralphman.testing import bootstrap  # noqa: F401
from ralphman.shared import chat_store_guard, network_guard


def setUpModule():
    """Install both per-module guards (network + chat-store flush)."""
    network_guard.setUpModule()
    chat_store_guard.setUpModule()


def tearDownModule():
    """Uninstall both per-module guards; the store guard reports leaks."""
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()


from ralphman.tests.chats_helpers import (
    ChatStore,
    chat_db_path,
    inspect_connect,
    journal_mode_of,
)


class TimeBasedFlushTest(unittest.TestCase):
    """Buffered catalogue writes are flushed within a time bound.

    The count-based path (_COMMIT_EVERY) is unchanged; these tests cover
    the additive timer-thread flush: with fewer than _COMMIT_EVERY
    writes pending, the store must still commit within ~_FLUSH_INTERVAL
    seconds of the first pending write.
    """

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-chats-flush-test-")
        self.catalogue = os.path.join(self.tmpdir, "chats.db")

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _updated_in_raw_db(self, chat_id):
        """Read the catalogue's updated timestamp from a separate connection.

        A separate connection only sees committed data, so this proves
        the buffered write actually reached disk rather than sitting in
        the store's open transaction.
        """
        conn = inspect_connect(self.catalogue)
        try:
            row = conn.execute(
                "SELECT updated FROM chats WHERE id = ?", (chat_id,)
            ).fetchone()
            return row[0] if row else None
        finally:
            conn.close()

    def test_buffered_writes_flush_within_time_bound(self):
        """Fewer than _COMMIT_EVERY writes still flush within the interval."""
        store = ChatStore(self.catalogue, journal_mode="OFF",
                          flush_interval=0.05)
        try:
            chat = store.create_chat("A")
            before = store.get_chat(chat["id"])["updated"]
            # One write: well below _COMMIT_EVERY, so only the timer can
            # flush it.
            store.add_message(chat["id"], "user", "hello")
            self.assertLess(store._pending_writes, ChatStore._COMMIT_EVERY)
            deadline = time.time() + 2.0
            while self._updated_in_raw_db(chat["id"]) == before:
                if time.time() > deadline:
                    self.fail("buffered write was not flushed within 2s")
                time.sleep(0.01)
        finally:
            store.close()

    def test_flush_commits_log_a_failed_commit(self):
        """A failing commit in the flush path is logged, not swallowed.

        Both commit sites in ``_flush_commits`` (the catalogue commit and
        the per-chat loop) used to discard sqlite errors with a bare
        ``pass``. The swallow behavior is unchanged: the flush continues
        to the next connection and pending writes stay pending.
        """
        store = ChatStore(self.catalogue, journal_mode="OFF",
                          flush_interval=3600.0)
        try:
            chat = store.create_chat("A")
            chat_id = chat["id"]
            conn = store._connect_chat(chat_id)

            def boom(*args, **kwargs):
                raise sqlite3.OperationalError("commit exploded")

            # sqlite3.Connection's attributes are read-only, so the
            # failing commit is swapped on a thin proxy forwarding
            # everything else to the real connection.
            class _BrokenCommit:
                def commit(self):
                    return boom()

                def __getattr__(self, name):
                    return getattr(conn, name)

            store._chat_connections[chat_id] = _BrokenCommit()
            store._chat_pending[chat_id] = 1
            # A buffered write is what makes the flush reach this chat at
            # all: ``_flush_commits`` clears ``_pending_writes`` up front
            # and only commits chats whose own marker is set.
            store._pending_writes = 1
            with self.assertLogs("ralphman.chats.messages",
                                 level=logging.WARNING) as logs:
                store._flush_commits()
            self.assertTrue(any("commit failed for chat %s" % chat_id
                                in r.getMessage() for r in logs.records))
            record = [r for r in logs.records
                      if "commit failed for" in r.getMessage()][0]
            self.assertIsNotNone(record.exc_info)
            # The pending marker is left alone: the write is still
            # pending because the commit did not land.
            self.assertEqual(store._chat_pending.get(chat_id), 1)
        finally:
            store.close()

    def test_close_flushes_pending_writes(self):
        """close() still flushes everything, even below the count bound."""
        store = ChatStore(self.catalogue, journal_mode="OFF",
                          flush_interval=3600.0)
        chat = store.create_chat("A")
        before = store.get_chat(chat["id"])["updated"]
        store.add_message(chat["id"], "user", "hello")
        self.assertLess(store._pending_writes, ChatStore._COMMIT_EVERY)
        store.close()
        # The timer interval is huge, so only close() could have flushed.
        self.assertNotEqual(self._updated_in_raw_db(chat["id"]), before)

    def test_concurrent_add_message_with_timer_flush(self):
        """Parallel add_message calls plus the timer flush stay consistent."""
        store = ChatStore(self.catalogue, journal_mode="OFF",
                          flush_interval=0.01)
        errors = []

        def worker(n):
            try:
                for i in range(20):
                    store.add_message("c1", "user", "w%d-%d" % (n, i))
            except Exception as exc:  # pragma: no cover - failure path
                errors.append(exc)

        try:
            with store._catalogue() as conn:
                conn.execute(
                    "INSERT INTO chats (id, title, created, updated) "
                    "VALUES ('c1', 'Concurrent', 1.0, 1.0)")
            threads = [threading.Thread(target=worker, args=(n,))
                       for n in range(4)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(errors, [])
            messages = store.list_messages("c1")
            self.assertEqual(len(messages), 80)
            # Every message is durable (per-message commit) and the
            # catalogue timestamp reflects the writes.
            self.assertEqual(
                len({m["content"] for m in messages}), 80)
            self.assertGreater(store.get_chat("c1")["updated"], 1.0)
        finally:
            store.close()


class JournalModeSeamTest(unittest.TestCase):
    """The ``journal_mode`` seam on ``ChatStore`` is test-only.

    The production default (no argument) must keep WAL everywhere;
    an explicit value (e.g. ``"OFF"``) is the throwaway-database seam
    used by the API test modules.
    """

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-chats-seam-test-")
        self.catalogue = os.path.join(self.tmpdir, "chats.db")

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _journal_mode(self, db_path):
        # Reader-mode inspection: must not touch the file's mode.
        return journal_mode_of(db_path)

    def test_default_is_wal(self):
        # Production default: no journal_mode argument at all. The
        # catalogue is migrated eagerly at init; the per-chat database
        # is migrated lazily on first connect.
        store = ChatStore(self.catalogue)
        try:
            self.assertEqual(self._journal_mode(self.catalogue).lower(),
                             "wal")
            chat_id = store.create_chat("T")["id"]
            store.list_messages(chat_id)
            self.assertEqual(
                self._journal_mode(chat_db_path(chat_id,
                                                store.directory)).lower(),
                "wal")
        finally:
            store.close()

    def test_explicit_off_is_not_wal(self):
        store = ChatStore(self.catalogue, journal_mode="OFF")
        try:
            self.assertNotEqual(self._journal_mode(self.catalogue).lower(),
                                "wal")
            chat_id = store.create_chat("T")["id"]
            store.list_messages(chat_id)
            chat_path = chat_db_path(chat_id, store.directory)
            self.assertNotEqual(self._journal_mode(chat_path).lower(), "wal")
            self.assertFalse(os.path.exists(chat_path + "-wal"))
            self.assertFalse(os.path.exists(chat_path + "-shm"))
        finally:
            store.close()


if __name__ == "__main__":
    unittest.main()
