#!/usr/bin/env python3
"""Catalogue tests for the chat storage abstraction (ralphman/chats/base.py
and store.py): chat creation, listing, ordering/positions, rename/delete,
per-chat databases, connection lifecycle, and schema migrations.

Split out of the former ``test_chats.py`` (goal: split by area).
Shared fixtures live in ``chats_helpers.py``.

Run with:  python -m unittest ralphman.tests.test_chats_store -v
"""

import os
import sqlite3
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from chats_helpers import (  # noqa: E402
    OLD_CATALOGUE_DDL,
    OLD_MESSAGES_DDL,
    ChatNotFoundError,
    ChatStore,
    ChatTemplateMixin,
    _table_ddl,
    chat_db_path,
    get_schema,
    inspect_connect,
    remove_db_files,
)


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

    # -- migrations ----------------------------------------------------------

    def test_fresh_store_databases_are_at_latest_version(self):
        """A fresh ChatStore produces databases at the latest schema version."""
        chats_schema = get_schema("chats")
        messages_schema = get_schema("chat-messages")
        conn = inspect_connect(self.catalogue)
        try:
            self.assertEqual(chats_schema.current_version(conn),
                             chats_schema.latest_version)
        finally:
            conn.close()
        chat = self.store.create_chat("A")
        conn = inspect_connect(chat_db_path(chat["id"], self.store.directory))
        try:
            self.assertEqual(messages_schema.current_version(conn),
                             messages_schema.latest_version)
        finally:
            conn.close()

    def test_catalogue_is_migrated_eagerly_at_init(self):
        """The catalogue database exists and is migrated at store init."""
        self.assertTrue(os.path.isfile(self.catalogue))
        schema = get_schema("chats")
        conn = inspect_connect(self.catalogue)
        try:
            self.assertEqual(schema.current_version(conn), schema.latest_version)
            self.assertIsNotNone(_table_ddl(conn, "chats"))
        finally:
            conn.close()

    def test_old_code_catalogue_database_is_migrated(self):
        """A catalogue created by the old bootstrap is stamped and migrated.

        Migration 0001 leaves the schema untouched; migration 0002 adds
        the ``classified`` column (the auto-classifier guard) with a
        DEFAULT, so existing rows are backfilled and no data is lost.
        """
        self.store.close()
        # Recreate the catalogue the way the old bootstrap code did: plain
        # CREATE TABLE IF NOT EXISTS, no user_version stamp. (The setUp
        # store already migrated this file, so start from a fresh one.)
        remove_db_files(self.catalogue)
        conn = inspect_connect(self.catalogue)
        try:
            conn.execute(OLD_CATALOGUE_DDL)
            conn.execute("INSERT INTO chats (id, title, created, updated) "
                         "VALUES ('old1', 'Legacy', 1.0, 2.0)")
            conn.commit()
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 0)
            ddl_before = _table_ddl(conn, "chats")
        finally:
            conn.close()
        store = ChatStore(self.catalogue)
        try:
            schema = get_schema("chats")
            conn = inspect_connect(self.catalogue)
            try:
                self.assertEqual(schema.current_version(conn),
                                 schema.latest_version)
                # Migration 0002 added the classified column and
                # migration 0003 the position column; the rest of the
                # schema is unchanged.
                cols = [r[1] for r in conn.execute("PRAGMA table_info(chats)")]
                self.assertEqual(cols, ["id", "title", "created", "updated",
                                        "classified", "position"])
                self.assertNotEqual(ddl_before, _table_ddl(conn, "chats"))
                row = conn.execute(
                    "SELECT title, classified FROM chats WHERE id='old1'").fetchone()
                self.assertEqual(row[0], "Legacy")  # no data loss
                self.assertEqual(row[1], 0)  # backfilled by the DEFAULT
            finally:
                conn.close()
            self.assertEqual(store.list_chats()[0]["id"], "old1")
        finally:
            store.close()

    def test_v2_catalogue_backfills_positions_in_creation_order(self):
        """A user_version-2 catalogue migrates to 3 with positions backfilled.

        Existing rows (no position column) keep their creation order:
        positions are assigned 1.0, 2.0, ... in ``created ASC, id ASC``
        order, all distinct.
        """
        self.store.close()
        remove_db_files(self.catalogue)
        # Build the catalogue exactly as migration 2 left it: the
        # classified column exists, position does not, user_version = 2.
        conn = inspect_connect(self.catalogue)
        try:
            conn.execute("""CREATE TABLE chats (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                created REAL NOT NULL,
                updated REAL NOT NULL,
                classified INTEGER NOT NULL DEFAULT 0
            )""")
            conn.execute("INSERT INTO chats (id, title, created, updated) "
                         "VALUES ('c1', 'First', 3.0, 3.0)")
            conn.execute("INSERT INTO chats (id, title, created, updated) "
                         "VALUES ('c2', 'Second', 2.0, 2.0)")
            conn.execute("INSERT INTO chats (id, title, created, updated) "
                         "VALUES ('c3', 'Third', 1.0, 1.0)")
            conn.execute("PRAGMA user_version = 2")
            conn.commit()
        finally:
            conn.close()
        store = ChatStore(self.catalogue)
        try:
            schema = get_schema("chats")
            conn = inspect_connect(self.catalogue)
            try:
                self.assertEqual(schema.current_version(conn),
                                 schema.latest_version)
                self.assertEqual(schema.current_version(conn), 4)
                rows = conn.execute(
                    "SELECT id, position FROM chats "
                    "ORDER BY position ASC").fetchall()
            finally:
                conn.close()
            # Backfill follows created ASC, id ASC: c3 (1.0), c2 (2.0),
            # c1 (3.0) — distinct, preserving creation order.
            self.assertEqual([r[0] for r in rows], ["c3", "c2", "c1"])
            self.assertEqual([r[1] for r in rows], [1.0, 2.0, 3.0])
            # The store sees the same order and appends after the last.
            self.assertEqual([c["id"] for c in store.list_chats()],
                             ["c3", "c2", "c1"])
            new_chat = store.create_chat("Fourth")
            self.assertEqual(new_chat["position"], 4.0)
        finally:
            store.close()

    def test_v3_catalogue_gains_stop_flags_table(self):
        """A user_version-3 catalogue migrates to 4 with the stop-flag table.

        Migration 4 (goal 19) adds ``chat_stop_flags``; existing rows are
        untouched and the flag API round-trips on the migrated database.
        """
        self.store.close()
        remove_db_files(self.catalogue)
        # Build the catalogue exactly as migration 3 left it: no
        # chat_stop_flags table, user_version = 3.
        conn = inspect_connect(self.catalogue)
        try:
            conn.execute("""CREATE TABLE chats (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                created REAL NOT NULL,
                updated REAL NOT NULL,
                classified INTEGER NOT NULL DEFAULT 0,
                position REAL NOT NULL DEFAULT 0
            )""")
            conn.execute("INSERT INTO chats (id, title, created, updated, "
                         "position) VALUES ('c1', 'First', 1.0, 1.0, 1.0)")
            conn.execute("PRAGMA user_version = 3")
            conn.commit()
        finally:
            conn.close()
        store = ChatStore(self.catalogue)
        try:
            schema = get_schema("chats")
            conn = inspect_connect(self.catalogue)
            try:
                self.assertEqual(schema.current_version(conn), 4)
                self.assertIsNotNone(_table_ddl(conn, "chat_stop_flags"))
                # The pre-existing row survived the migration untouched.
                row = conn.execute(
                    "SELECT title FROM chats WHERE id='c1'").fetchone()
                self.assertEqual(row[0], "First")
            finally:
                conn.close()
            # The flag API round-trips on the migrated database.
            self.assertFalse(store.is_stop_set("c1"))
            store.set_stop_flag("c1")
            self.assertTrue(store.is_stop_set("c1"))
            store.set_stop_flag("c1")  # idempotent
            self.assertTrue(store.is_stop_set("c1"))
            store.clear_stop_flag("c1")
            self.assertFalse(store.is_stop_set("c1"))
            store.clear_stop_flag("c1")  # idempotent
            self.assertFalse(store.is_stop_set("c1"))
        finally:
            store.close()

    def test_stop_flag_round_trip_and_delete_removes_flag(self):
        """set/clear/is_stop_set round-trip; delete_chat removes the flag row."""
        chat = self.store.create_chat("A")
        self.assertFalse(self.store.is_stop_set(chat["id"]))
        self.store.set_stop_flag(chat["id"])
        self.assertTrue(self.store.is_stop_set(chat["id"]))
        # The flag is durable: a fresh store on the same catalogue sees it.
        reopened = ChatStore(self.catalogue)
        try:
            self.assertTrue(reopened.is_stop_set(chat["id"]))
        finally:
            reopened.close()
        self.store.delete_chat(chat["id"])
        conn = inspect_connect(self.catalogue)
        try:
            rows = conn.execute(
                "SELECT 1 FROM chat_stop_flags WHERE chat_id=?",
                (chat["id"],)).fetchall()
        finally:
            conn.close()
        self.assertEqual(rows, [])

    def test_old_code_chat_database_is_migrated_without_change(self):
        """A per-chat database from the old bootstrap is stamped on connect.

        The schema must be unchanged and existing messages must survive.
        """
        self.store.close()
        chat_id = "legacy01"
        with self.store._catalogue() as conn:
            conn.execute("INSERT INTO chats (id, title, created, updated) "
                         "VALUES (?, 'Legacy', 1.0, 2.0)", (chat_id,))
        path = chat_db_path(chat_id, self.store.directory)
        remove_db_files(path)
        conn = inspect_connect(path)
        try:
            conn.execute(OLD_MESSAGES_DDL)
            conn.execute(
                "INSERT INTO messages (role, content, created) "
                "VALUES ('user', 'old message', 1.0)")
            conn.commit()
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 0)
            ddl_before = _table_ddl(conn, "messages")
        finally:
            conn.close()
        store = ChatStore(self.catalogue)
        try:
            # The database is migrated lazily on connect; trigger the
            # store's connect so the legacy database is stamped before
            # inspecting it.
            messages = store.list_messages(chat_id)
            schema = get_schema("chat-messages")
            conn = inspect_connect(path)
            try:
                self.assertEqual(schema.current_version(conn),
                                 schema.latest_version)
                # Migration 0002 added the nullable ``usage`` column
                # for usage); the rest of the schema is unchanged.
                cols = [r[1] for r in conn.execute("PRAGMA table_info(messages)")]
                # ALTER TABLE ADD COLUMN appends, so usage sits last.
                self.assertEqual(cols, ["seq", "role", "content", "tool_calls",
                                        "tool_call_id", "created", "usage"])
                # Goal F1: migration 0003 added the compactions table;
                # the messages table itself is untouched by it.
                self.assertIsNotNone(_table_ddl(conn, "compactions"))
                self.assertNotEqual(ddl_before, _table_ddl(conn, "messages"))
            finally:
                conn.close()
            self.assertEqual(len(messages), 1)
            self.assertEqual(messages[0]["content"], "old message")
            # Old messages predate the usage column: no usage key.
            self.assertNotIn("usage", messages[0])
            # And the migrated database still accepts writes.
            store.add_message(chat_id, "user", "new message")
            self.assertEqual(len(store.list_messages(chat_id)), 2)
        finally:
            store.close()


if __name__ == "__main__":
    unittest.main()