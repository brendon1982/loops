#!/usr/bin/env python3
"""Unit tests for the chat storage abstraction (ralphman/chats.py).

Run with:  python -m unittest ralphman.tests.test_chats -v
"""

import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))

from tools.test_db import inspect_connect, journal_mode_of  # noqa: E402

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "migrations"))

# Import the migrations package the same way chats.py does, so both refer
# to the same module object (and the same schema registry). Importing the
# package also imports chat_migrations, registering its schemas.
try:
    from ralphman import migrations
except ImportError:  # running with ralphman/ itself on sys.path
    import migrations

import chat_migrations  # noqa: E402,F401  (registers the schemas)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from db_template import ChatTemplateMixin  # noqa: E402
from chats import ChatNotFoundError, ChatStore, chat_db_path  # noqa: E402

get_schema = migrations.get_schema

# The DDL the old bootstrap code used (CREATE TABLE IF NOT EXISTS), kept
# here verbatim so the old-code-database test below can reproduce a
# database exactly as the pre-migration code would have created it.
OLD_CATALOGUE_DDL = """CREATE TABLE IF NOT EXISTS chats (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    created REAL NOT NULL,
    updated REAL NOT NULL
)"""

OLD_MESSAGES_DDL = """CREATE TABLE IF NOT EXISTS messages (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    role TEXT NOT NULL,
    content TEXT NOT NULL DEFAULT '',
    tool_calls TEXT,
    tool_call_id TEXT,
    created REAL NOT NULL
)"""


def _table_ddl(conn, table):
    """Return the stored CREATE statement for ``table`` from sqlite_master."""
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name=?",
        (table,),
    ).fetchone()
    return row[0] if row else None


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

    # -- position / ordering (goal 69) ---------------------------------------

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

    # -- messages -----------------------------------------------------------

    def test_new_chat_has_no_messages(self):
        chat = self.store.create_chat()
        self.assertEqual(self.store.list_messages(chat["id"]), [])

    def test_add_message_returns_stored_message(self):
        chat = self.store.create_chat()
        message = self.store.add_message(chat["id"], "user", "hello")
        self.assertEqual(message["role"], "user")
        self.assertEqual(message["content"], "hello")
        self.assertEqual(message["seq"], 1)

    def test_messages_are_ordered_oldest_first(self):
        chat = self.store.create_chat()
        self.store.add_message(chat["id"], "user", "one")
        self.store.add_message(chat["id"], "assistant", "two")
        self.store.add_message(chat["id"], "user", "three")
        messages = self.store.list_messages(chat["id"])
        self.assertEqual([m["content"] for m in messages],
                         ["one", "two", "three"])
        self.assertEqual([m["seq"] for m in messages], [1, 2, 3])

    def test_messages_survive_a_new_store_instance(self):
        chat = self.store.create_chat()
        self.store.add_message(chat["id"], "user", "persisted")
        # Same test-only journal-mode seam as the setUp store: the
        # cached catalogue connection of ``self.store`` is still open,
        # and switching it to WAL under that open connection fails with
        # "database is locked" (the seam exists precisely for this).
        reopened = ChatStore(self.catalogue,
                             journal_mode=self.template_journal_mode)
        messages = reopened.list_messages(chat["id"])
        self.assertEqual(len(messages), 1)
        self.assertEqual(messages[0]["content"], "persisted")

    def test_tool_calls_round_trip(self):
        chat = self.store.create_chat()
        calls = [{"id": "c1", "type": "function",
                  "function": {"name": "run_command",
                               "arguments": "{\"command\": \"ls\"}"}}]
        self.store.add_message(chat["id"], "assistant", "", tool_calls=calls)
        messages = self.store.list_messages(chat["id"])
        self.assertEqual(messages[0]["tool_calls"], calls)

    def test_tool_message_round_trip(self):
        chat = self.store.create_chat()
        self.store.add_message(chat["id"], "tool", "output", tool_call_id="c1")
        messages = self.store.list_messages(chat["id"])
        self.assertEqual(messages[0]["tool_call_id"], "c1")

    def test_usage_round_trips_through_add_and_list(self):
        """Goal 47: a usage dict written via add_message comes back as a dict."""
        chat = self.store.create_chat()
        usage = {"prompt_tokens": 100, "completion_tokens": 20,
                 "total_tokens": 120}
        self.store.add_message(chat["id"], "assistant", "hi", usage=usage)
        messages = self.store.list_messages(chat["id"])
        self.assertEqual(messages[0]["usage"], usage)
        # The stored message returned by add_message carries it too.
        stored = self.store.add_message(chat["id"], "assistant", "again",
                                        usage=usage)
        self.assertEqual(stored["usage"], usage)

    def test_message_without_usage_has_no_usage_key(self):
        """Goal 47: no usage written means no usage key (not an empty dict)."""
        chat = self.store.create_chat()
        self.store.add_message(chat["id"], "assistant", "hi")
        messages = self.store.list_messages(chat["id"])
        self.assertNotIn("usage", messages[0])

    def test_invalid_role_raises(self):
        chat = self.store.create_chat()
        with self.assertRaises(ValueError):
            self.store.add_message(chat["id"], "wizard", "poof")

    def test_add_message_to_unknown_chat_raises(self):
        with self.assertRaises(ChatNotFoundError):
            self.store.add_message("nope", "user", "hi")

    def test_clear_messages_keeps_chat(self):
        chat = self.store.create_chat("Keep")
        self.store.add_message(chat["id"], "user", "hi")
        self.store.clear_messages(chat["id"])
        self.assertEqual(self.store.list_messages(chat["id"]), [])
        self.assertEqual(self.store.get_chat(chat["id"])["title"], "Keep")

    def test_message_database_is_sqlite(self):
        chat = self.store.create_chat()
        path = chat_db_path(chat["id"], self.store.directory)
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(16), b"SQLite format 3\x00")

    # -- migrations ----------------------------------------------------------

    def _remove_db_files(self, path):
        """Delete a database file and any WAL/SHM sidecars."""
        for candidate in (path, path + "-wal", path + "-shm"):
            try:
                os.remove(candidate)
            except FileNotFoundError:
                pass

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
        the ``classified`` column (goal 2's auto-classifier guard) with a
        DEFAULT, so existing rows are backfilled and no data is lost.
        """
        self.store.close()
        # Recreate the catalogue the way the old bootstrap code did: plain
        # CREATE TABLE IF NOT EXISTS, no user_version stamp. (The setUp
        # store already migrated this file, so start from a fresh one.)
        self._remove_db_files(self.catalogue)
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
        self._remove_db_files(self.catalogue)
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
                self.assertEqual(schema.current_version(conn), 3)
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
        self._remove_db_files(path)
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
                # (goal 47); the rest of the schema is unchanged.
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


class CompactionStorageTest(ChatTemplateMixin, unittest.TestCase):
    """Goal F1: compaction storage — migration, record/list round-trips."""

    # setUp/tearDown come from the shared template harness.

    def test_old_chat_database_gains_compactions_table(self):
        """A user_version-2 chat database migrates to 3 additively.

        The messages table is untouched (old messages readable
        unchanged) and the new ``compactions`` table starts empty.
        """
        self.store.close()
        chat_id = "legacy02"
        with self.store._catalogue() as conn:
            conn.execute("INSERT INTO chats (id, title, created, updated) "
                         "VALUES (?, 'Legacy', 1.0, 2.0)", (chat_id,))
        path = chat_db_path(chat_id, self.store.directory)
        self._remove_db_files(path)
        conn = inspect_connect(path)
        try:
            # Build the database exactly as migration 2 left it: the
            # usage column exists, no compactions table, version 2.
            conn.execute("""CREATE TABLE messages (
                seq INTEGER PRIMARY KEY AUTOINCREMENT,
                role TEXT NOT NULL,
                content TEXT NOT NULL DEFAULT '',
                tool_calls TEXT,
                tool_call_id TEXT,
                created REAL NOT NULL,
                usage TEXT
            )""")
            conn.execute(
                "INSERT INTO messages (role, content, created) "
                "VALUES ('user', 'old message', 1.0)")
            conn.execute("PRAGMA user_version = 2")
            conn.commit()
        finally:
            conn.close()
        store = ChatStore(self.catalogue)
        try:
            messages = store.list_messages(chat_id)
            schema = get_schema("chat-messages")
            conn = inspect_connect(path)
            try:
                self.assertEqual(schema.current_version(conn),
                                 schema.latest_version)
                self.assertEqual(schema.current_version(conn), 3)
                cols = [r[1] for r in conn.execute("PRAGMA table_info(messages)")]
                self.assertEqual(cols, ["seq", "role", "content", "tool_calls",
                                        "tool_call_id", "created", "usage"])
                self.assertIsNotNone(_table_ddl(conn, "compactions"))
                count = conn.execute(
                    "SELECT COUNT(*) FROM compactions").fetchone()[0]
                self.assertEqual(count, 0)
            finally:
                conn.close()
            # Old messages readable unchanged.
            self.assertEqual(len(messages), 1)
            self.assertEqual(messages[0]["content"], "old message")
            self.assertEqual(messages[0]["role"], "user")
            # No compactions recorded yet.
            self.assertEqual(store.list_compactions(chat_id), [])
        finally:
            store.close()

    def test_record_and_list_compactions_round_trip(self):
        chat = self.store.create_chat("A")
        chat_id = chat["id"]
        record = self.store.record_compaction(
            chat_id, ["call_1", "call_2"], "summary text")
        self.assertEqual(record["tool_call_ids"], ["call_1", "call_2"])
        self.assertEqual(record["summary"], "summary text")
        self.assertIsInstance(record["id"], int)
        self.assertGreater(record["created"], 0)
        listed = self.store.list_compactions(chat_id)
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0]["id"], record["id"])
        self.assertEqual(listed[0]["tool_call_ids"], ["call_1", "call_2"])
        self.assertEqual(listed[0]["summary"], "summary text")

    def test_compactions_accumulate_oldest_first(self):
        chat = self.store.create_chat("A")
        chat_id = chat["id"]
        first = self.store.record_compaction(chat_id, ["a"], "first")
        second = self.store.record_compaction(chat_id, ["b", "c"], "second")
        listed = self.store.list_compactions(chat_id)
        self.assertEqual([c["id"] for c in listed],
                         [first["id"], second["id"]])
        self.assertEqual([c["summary"] for c in listed], ["first", "second"])
        self.assertEqual(listed[0]["tool_call_ids"], ["a"])
        self.assertEqual(listed[1]["tool_call_ids"], ["b", "c"])

    def test_record_compaction_empty_ids_and_summary(self):
        chat = self.store.create_chat("A")
        record = self.store.record_compaction(chat["id"], [], "")
        self.assertEqual(record["tool_call_ids"], [])
        self.assertEqual(record["summary"], "")
        listed = self.store.list_compactions(chat["id"])
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0]["tool_call_ids"], [])

    def test_compactions_survive_a_new_store_instance(self):
        chat = self.store.create_chat("A")
        chat_id = chat["id"]
        self.store.record_compaction(chat_id, ["x"], "persisted")
        self.store.close()
        store = ChatStore(self.catalogue,
                          journal_mode=self.template_journal_mode)
        try:
            listed = store.list_compactions(chat_id)
            self.assertEqual(len(listed), 1)
            self.assertEqual(listed[0]["tool_call_ids"], ["x"])
            self.assertEqual(listed[0]["summary"], "persisted")
        finally:
            store.close()

    def test_compactions_are_per_chat(self):
        a = self.store.create_chat("A")["id"]
        b = self.store.create_chat("B")["id"]
        self.store.record_compaction(a, ["x"], "in A")
        self.assertEqual(self.store.list_compactions(b), [])
        self.assertEqual(len(self.store.list_compactions(a)), 1)

    def test_compactions_unknown_chat_raises(self):
        with self.assertRaises(ChatNotFoundError):
            self.store.record_compaction("nope", ["x"], "s")
        with self.assertRaises(ChatNotFoundError):
            self.store.list_compactions("nope")

    def test_delete_chat_removes_compactions_with_database(self):
        chat_id = self.store.create_chat("A")["id"]
        self.store.record_compaction(chat_id, ["x"], "s")
        self.store.delete_chat(chat_id)
        with self.assertRaises(ChatNotFoundError):
            self.store.list_compactions(chat_id)

    def _remove_db_files(self, path):
        for candidate in (path, path + "-wal", path + "-shm"):
            try:
                os.remove(candidate)
            except FileNotFoundError:
                pass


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