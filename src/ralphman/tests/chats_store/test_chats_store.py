#!/usr/bin/env python3
"""Catalogue tests for the chat storage abstraction (ralphman/chats/base.py
and store.py): chat creation, listing, ordering/positions, rename/delete,
per-chat databases, and connection lifecycle.

Split out of the former ``test_chats.py`` (goal: split by area); the
schema-migration tests live in ``test_chats_store_migrations.py``.
Shared fixtures live in ``chats_helpers.py``.

Run with:  python -m unittest ralphman.tests.chats_store.test_chats_store -v
"""

import logging
import os
import sqlite3
import sys
import unittest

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
    ChatNotFoundError,
    ChatTemplateMixin,
    chat_db_path,
)
from ralphman.chats import ChatStoreClosedError

class ChatStoreTest(ChatTemplateMixin, unittest.TestCase):
    # setUp/tearDown come from the shared template harness
    # (db_template.py): one pre-migrated catalogue per class, one copy
    # per test. ``self.catalogue`` is the copied catalogue path and
    # ``self.store`` the opened store (closed on teardown). The
    # ``journal_mode="OFF"`` seam is test-only; data isolation is
    # unchanged (per-chat databases are created lazily inside the
    # per-test directory).

    # -- catalogue ---------------------------------------------------------

    def test_new_store_has_no_chats(self):
        self.assertEqual(self.store.list_chats(), [])

    def test_create_chat_adds_catalogue_entry(self):
        chat = self.store.create_chat("First")
        self.assertTrue(chat["id"])
        self.assertEqual(chat["title"], "First")
        chats = self.store.list_chats()
        self.assertEqual(len(chats), 1)
        self.assertEqual(chats[0]["id"], chat["id"])
        self.assertEqual(chats[0]["title"], "First")

    def test_create_chat_default_title(self):
        chat = self.store.create_chat()
        self.assertTrue(chat["title"].startswith("Chat "))

    def test_create_chat_blank_title_falls_back(self):
        chat = self.store.create_chat("   ")
        self.assertTrue(chat["title"].startswith("Chat "))

    def test_list_chats_is_oldest_first(self):
        first = self.store.create_chat("A")
        second = self.store.create_chat("B")
        chats = self.store.list_chats()
        self.assertEqual([c["id"] for c in chats], [first["id"], second["id"]])

    # -- position / ordering -------------------------------------------------

    def test_create_chat_appends_with_increasing_positions(self):
        first = self.store.create_chat("A")
        second = self.store.create_chat("B")
        third = self.store.create_chat("C")
        self.assertEqual(first["position"], 1.0)
        self.assertEqual(second["position"], 2.0)
        self.assertEqual(third["position"], 3.0)

    def test_scoped_root_round_trips_and_defaults_to_null(self):
        """A new chat has no scope (NULL = server default); set/clear round-trip."""
        chat = self.store.create_chat("A")
        self.assertIsNone(self.store.get_scoped_root(chat["id"]))
        updated = self.store.set_scoped_root(chat["id"], "/work/alpha")
        self.assertEqual(updated["scoped_root"], "/work/alpha")
        self.assertEqual(self.store.get_scoped_root(chat["id"]), "/work/alpha")
        # Clearing returns to the server-default scope.
        self.store.set_scoped_root(chat["id"], None)
        self.assertIsNone(self.store.get_scoped_root(chat["id"]))

    def test_get_scoped_root_unknown_chat_raises(self):
        with self.assertRaises(ChatNotFoundError):
            self.store.get_scoped_root("nope")
        with self.assertRaises(ChatNotFoundError):
            self.store.set_scoped_root("nope", "/work/alpha")

    def test_list_chats_exposes_position_and_orders_by_it(self):
        a = self.store.create_chat("A")
        b = self.store.create_chat("B")
        c = self.store.create_chat("C")
        chats = self.store.list_chats()
        self.assertEqual([ch["id"] for ch in chats],
                         [a["id"], b["id"], c["id"]])
        self.assertEqual([ch["position"] for ch in chats], [1.0, 2.0, 3.0])
        # The internal classified flag stays hidden from the UI contract.
        self.assertNotIn("classified", chats[0])

    def test_reorder_chat_moves_between_two_others(self):
        a = self.store.create_chat("A")
        b = self.store.create_chat("B")
        c = self.store.create_chat("C")
        # Move B between A (1.0) and C (3.0): midpoint lands at 2.0.
        moved = self.store.reorder_chat(b["id"], 2.0)
        self.assertEqual(moved["position"], 2.0)
        # Move C before A with a midpoint value: order becomes C, A, B.
        self.store.reorder_chat(c["id"], 0.5)
        chats = self.store.list_chats()
        self.assertEqual([ch["id"] for ch in chats],
                         [c["id"], a["id"], b["id"]])
        self.assertEqual([ch["position"] for ch in chats], [0.5, 1.0, 2.0])

    def test_reorder_unknown_chat_raises(self):
        with self.assertRaises(ChatNotFoundError):
            self.store.reorder_chat("nope", 1.0)

    def test_reorder_keeps_rename_and_delete_working(self):
        """rename/delete still work on a chat with a position."""
        chat = self.store.create_chat("Old")
        renamed = self.store.rename_chat(chat["id"], "New")
        self.assertEqual(renamed["title"], "New")
        self.assertEqual(renamed["position"], 1.0)
        self.store.delete_chat(chat["id"])
        self.assertEqual(self.store.list_chats(), [])

    def test_get_chat_returns_record(self):
        chat = self.store.create_chat("Find me")
        found = self.store.get_chat(chat["id"])
        self.assertEqual(found["title"], "Find me")

    def test_get_unknown_chat_raises(self):
        with self.assertRaises(ChatNotFoundError):
            self.store.get_chat("nope")

    def test_rename_chat(self):
        chat = self.store.create_chat("Old")
        renamed = self.store.rename_chat(chat["id"], "New")
        self.assertEqual(renamed["title"], "New")

    def test_rename_to_blank_raises(self):
        chat = self.store.create_chat("Old")
        with self.assertRaises(ValueError):
            self.store.rename_chat(chat["id"], "  ")

    def test_delete_chat_removes_catalogue_entry(self):
        chat = self.store.create_chat("Doomed")
        self.store.delete_chat(chat["id"])
        self.assertEqual(self.store.list_chats(), [])
        with self.assertRaises(ChatNotFoundError):
            self.store.get_chat(chat["id"])

    def test_delete_unknown_chat_raises(self):
        with self.assertRaises(ChatNotFoundError):
            self.store.delete_chat("nope")

    def test_catalogue_is_sqlite(self):
        self.store.create_chat("x")
        with open(self.catalogue, "rb") as fh:
            self.assertEqual(fh.read(16), b"SQLite format 3\x00")

    def test_each_chat_has_its_own_database(self):
        a = self.store.create_chat("A")
        b = self.store.create_chat("B")
        self.assertNotEqual(chat_db_path(a["id"], self.store.directory),
                            chat_db_path(b["id"], self.store.directory))
        self.assertTrue(os.path.isfile(chat_db_path(a["id"], self.store.directory)))
        self.assertTrue(os.path.isfile(chat_db_path(b["id"], self.store.directory)))

    def test_delete_chat_removes_its_database(self):
        chat = self.store.create_chat("A")
        path = chat_db_path(chat["id"], self.store.directory)
        self.assertTrue(os.path.isfile(path))
        self.store.delete_chat(chat["id"])
        self.assertFalse(os.path.isfile(path))

    # -- closing connections before delete ----------------------------------

    def test_delete_chat_closes_open_connection(self):
        """Deleting a chat closes its open connection so the file is unlocked."""
        chat = self.store.create_chat("A")
        conn = self.store._connect_chat(chat["id"])
        self.assertIn(chat["id"], self.store._chat_connections)
        self.store.delete_chat(chat["id"])
        self.assertNotIn(chat["id"], self.store._chat_connections)
        with self.assertRaises(sqlite3.ProgrammingError):
            conn.execute("SELECT 1")

    def test_delete_chat_removes_file_even_with_open_connection(self):
        """The chat database file is gone even if a connection was left open."""
        chat = self.store.create_chat("A")
        path = chat_db_path(chat["id"], self.store.directory)
        self.store._connect_chat(chat["id"])  # leave a connection open
        self.store.delete_chat(chat["id"])
        self.assertFalse(os.path.isfile(path))

    def test_delete_chat_does_not_close_other_chats_connections(self):
        """Closing one chat's connection leaves other chats untouched."""
        a = self.store.create_chat("A")
        b = self.store.create_chat("B")
        conn_a = self.store._connect_chat(a["id"])
        conn_b = self.store._connect_chat(b["id"])
        self.store.delete_chat(a["id"])
        # conn_a is closed; conn_b still works.
        self.assertEqual(conn_b.execute("SELECT 1").fetchone()[0], 1)
        conn_a.close()
        conn_b.close()

    def test_close_chat_releases_connection(self):
        """close_chat closes the cached connection without deleting the chat."""
        chat = self.store.create_chat("A")
        conn = self.store._connect_chat(chat["id"])
        self.store.close_chat(chat["id"])
        self.assertNotIn(chat["id"], self.store._chat_connections)
        with self.assertRaises(sqlite3.ProgrammingError):
            conn.execute("SELECT 1")

    def test_close_chat_unknown_chat_is_noop(self):
        self.store.close_chat("nope")  # must not raise

    def test_close_paths_log_when_commit_or_close_fails(self):
        """A failing commit/close during chat teardown is logged, not swallowed.

        The store's teardown handlers used to discard sqlite errors with
        a bare ``pass``; they now emit a warning with the traceback
        while keeping the same swallow behavior (teardown continues).
        """
        chat = self.store.create_chat("A")
        conn = self.store._connect_chat(chat["id"])

        def boom(*args, **kwargs):
            raise sqlite3.OperationalError("teardown exploded")

        # sqlite3.Connection's attributes are read-only, so the failing
        # methods are swapped on a thin proxy that forwards everything
        # else to the real connection (which stays usable afterwards).
        class _BrokenProxy:
            def commit(self):
                return boom()

            def close(self):
                return boom()

            def __getattr__(self, name):
                return getattr(conn, name)

        proxy = _BrokenProxy()
        self.store._chat_connections[chat["id"]] = proxy
        try:
            with self.assertLogs("ralphman.chats.store",
                                 level=logging.WARNING) as logs:
                self.store._close_chat_connections(chat["id"])
        finally:
            self.store._chat_connections.pop(chat["id"], None)
        messages = [r.getMessage() for r in logs.records]
        self.assertTrue(any("final commit before close failed" in m
                            for m in messages))
        self.assertTrue(any("connection close failed" in m
                            for m in messages))
        # The identifying id is in the record, and the traceback travels
        # with it rather than being dropped.
        record = [r for r in logs.records
                  if "final commit before close failed" in r.getMessage()][0]
        self.assertIn(chat["id"], record.getMessage())
        self.assertIsNotNone(record.exc_info)

        # The store's close() path logs a catalogue close failure the
        # same way.
        catalogue_conn = self.store._catalogue_connection
        self.store._catalogue_connection = proxy
        with self.assertLogs("ralphman.chats.store",
                             level=logging.WARNING) as logs:
            try:
                self.store.close()
            finally:
                self.store._catalogue_connection = catalogue_conn
        self.assertTrue(any("catalogue connection close failed"
                            in r.getMessage() for r in logs.records))

    def test_connect_chat_reuses_cached_connection(self):
        """Repeated _connect_chat calls reuse the same open connection."""
        chat = self.store.create_chat("A")
        first = self.store._connect_chat(chat["id"])
        second = self.store._connect_chat(chat["id"])
        self.assertIs(first, second)
        first.close()

    def test_connection_usable_across_threads(self):
        """A cached connection can be used (and closed) from any thread.

        Connections are opened with check_same_thread=False so the HTTP
        server thread can close a connection opened by another thread
        (needed so delete_chat can release the file lock on Windows).
        """
        import threading
        chat = self.store.create_chat("A")
        self.store._connect_chat(chat["id"])  # opened on this thread
        result = {}

        def worker():
            conn = self.store._connect_chat(chat["id"])
            result["value"] = conn.execute("SELECT 1").fetchone()[0]

        thread = threading.Thread(target=worker)
        thread.start()
        thread.join()
        self.assertEqual(result["value"], 1)
        # The cached connection is still usable from the original thread.
        self.assertEqual(
            self.store._connect_chat(chat["id"]).execute("SELECT 1").fetchone()[0], 1)
        # And it can be closed from a different thread without raising.
        closer = threading.Thread(
            target=self.store.close_chat, args=(chat["id"],))
        closer.start()
        closer.join()
        self.assertNotIn(chat["id"], self.store._chat_connections)

    def test_connection_reopened_after_close(self):
        """After close_chat, the next operation opens a fresh connection."""
        chat = self.store.create_chat("A")
        self.store._connect_chat(chat["id"])
        self.store.close_chat(chat["id"])
        self.store.add_message(chat["id"], "user", "still works")
        self.assertEqual(self.store.list_messages(chat["id"])[0]["content"],
                         "still works")

    def test_connect_after_store_close_is_refused(self):
        """A connect racing close() must not cache a connection post-close.

        A worker whose ``_ensure_open`` passed can still reach
        ``_connect_chat`` after a concurrent ``close()``: close pops
        and closes the cached connections under ``_chat_conn_lock``, so
        a late connection created outside that lock would be stranded
        open on a closed store — and the create-vs-pop interleave is a
        connect-vs-close race on the sqlite connection itself (an
        access violation on Windows). ``_connect_chat`` re-checks the
        closed flag under the lock, so the loser of the race gets a
        :class:`ChatStoreClosedError` instead of a live handle.
        """
        import threading
        chat = self.store.create_chat("A")
        # create_chat eagerly opens (and caches) the chat's connection;
        # drop the cache so the racing connect takes the create path.
        self.store.close_chat(chat["id"])
        entered = threading.Event()
        release = threading.Event()
        real_migrate = type(self.store)._migrate_chat_db

        def racing_migrate(store, chat_id):
            real_migrate(store, chat_id)
            # Hold the thread inside _connect_chat (lock held, cache
            # miss decided) while close() finishes on the main thread.
            entered.set()
            release.wait(5)

        type(self.store)._migrate_chat_db = racing_migrate
        errors = []

        def worker():
            try:
                self.store._connect_chat(chat["id"])
            except BaseException as exc:  # noqa: BLE001 - asserted below
                errors.append(exc)

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        try:
            self.assertTrue(entered.wait(5))
            # close() must not block on the in-flight connect: the lock
            # is only held for the short dict/cache work, and the
            # racing thread is parked inside the migration step.
            self.store.close()
            release.set()
            thread.join(5)
        finally:
            type(self.store)._migrate_chat_db = real_migrate
        self.assertFalse(thread.is_alive())
        self.assertEqual(len(errors), 1, "expected ChatStoreClosedError")
        self.assertIsInstance(errors[0], ChatStoreClosedError)
        # Nothing was cached for a store that is already closed.
        self.assertNotIn(chat["id"], self.store._chat_connections)


if __name__ == "__main__":
    unittest.main()
