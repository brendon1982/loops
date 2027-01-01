#!/usr/bin/env python3
"""Schema-migration tests for the chat storage abstraction
(ralphman/chats/base.py and store.py): fresh-database versions, eager
catalogue migration, old-code catalogue/chat database upgrades, the v2
position backfill, and the v3 stop-flag table.

Split out of ``test_chats_store.py`` (goal: split by area) so each test
module stays under the file-size guardrail. Shared fixtures live in
``chats_helpers.py``.

Run with:  python -m unittest ralphman.tests.chats_store.test_chats_store_migrations -v
"""

import os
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


class ChatStoreMigrationTest(ChatTemplateMixin, unittest.TestCase):
    # setUp/tearDown come from the shared template harness
    # (db_template.py): one pre-migrated catalogue per class, one copy
    # per test. ``self.catalogue`` is the copied catalogue path and
    # ``self.store`` the opened store (closed on teardown).

    # -- migrations ----------------------------------------------------------

    def test_v5_catalogue_gains_scoped_root_column(self):
        """A user_version-5 catalogue upgrades with the scoped_root column.

        The step-up path: start from a catalogue stamped at the previous
        version (a fresh-DB test would run all migrations from 0 and
        pass silently on a missing registration), verify the nullable
        ``scoped_root`` column exists with NULL for existing rows (no
        backfill), and that the store reads and writes it through its
        own connect path.
        """
        self.store.close()
        remove_db_files(self.catalogue)
        # Build the catalogue exactly as migration 5 left it: the
        # card-links and stop-flag tables exist, scoped_root does not,
        # user_version = 5.
        conn = inspect_connect(self.catalogue)
        try:
            conn.execute("""CREATE TABLE chats (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                created REAL NOT NULL,
                updated REAL NOT NULL,
                classified INTEGER NOT NULL DEFAULT 0,
                position REAL
            )""")
            conn.execute("""CREATE TABLE chat_stop_flags (
                chat_id TEXT PRIMARY KEY,
                created REAL NOT NULL
            )""")
            conn.execute("""CREATE TABLE chat_card_links (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id TEXT NOT NULL,
                card_id TEXT NOT NULL,
                card_kind TEXT NOT NULL,
                created REAL NOT NULL,
                UNIQUE (chat_id, card_id, card_kind)
            )""")
            conn.execute("INSERT INTO chats (id, title, created, updated, "
                         "position) VALUES ('c1', 'Existing', 1.0, 1.0, 1.0)")
            conn.execute("PRAGMA user_version = 5")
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
                cols = [r[1] for r in conn.execute("PRAGMA table_info(chats)")]
                # ALTER TABLE ADD COLUMN appends, so the later chats
                # columns (scoped_root, then status) sit last. The
                # dropped ``archived`` column left no trace.
                self.assertEqual(cols, ["id", "title", "created", "updated",
                                        "classified", "position",
                                        "scoped_root", "status"])
                # Existing rows keep NULL: no backfill, no data loss.
                raw = conn.execute(
                    "SELECT title, scoped_root FROM chats WHERE id='c1'").fetchone()
                self.assertEqual(raw[0], "Existing")
                self.assertIsNone(raw[1])
            finally:
                conn.close()
            # The store reads the NULL default through its own connect path.
            self.assertIsNone(store.get_scoped_root("c1"))
            # Writing the scope round-trips; clearing with None restores
            # the server-default behavior.
            store.set_scoped_root("c1", "/work/alpha")
            self.assertEqual(store.get_scoped_root("c1"), "/work/alpha")
            store.set_scoped_root("c1", None)
            self.assertIsNone(store.get_scoped_root("c1"))
            # An unknown chat is not silently accepted.
            with self.assertRaises(ChatNotFoundError):
                store.get_scoped_root("nope")
        finally:
            store.close()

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
                # migration 0003 the position column; the later
                # migrations add no chats columns besides
                # ``scoped_root`` and ``status``, which sit last.
                cols = [r[1] for r in conn.execute("PRAGMA table_info(chats)")]
                self.assertEqual(cols, ["id", "title", "created", "updated",
                                        "classified", "position",
                                        "scoped_root", "status"])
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
                # Migration 3 added position; the catalogue migrates on
                # to the latest version in the same run (stop flags,
                # card links, scoped_root, subagent runs).
                self.assertEqual(schema.current_version(conn),
                                 schema.latest_version)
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

        Migration 4 adds ``chat_stop_flags``; existing rows are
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
                # Migration 4 added chat_stop_flags; the catalogue
                # migrates on to the latest version in the same run
                # (card links, scoped_root, subagent runs).
                self.assertEqual(schema.current_version(conn),
                                 schema.latest_version)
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

    def test_existing_messages_database_gains_attachments_column(self):
        """A database at the pre-attachments version is upgraded in place.

        The messages table gains the nullable ``attachments`` column with
        no backfill: existing rows keep NULL and stay readable, and the
        database keeps accepting writes.
        """
        self.store.close()
        chat_id = "legacy03"
        with self.store._catalogue() as conn:
            conn.execute("INSERT INTO chats (id, title, created, updated) "
                         "VALUES (?, 'Legacy', 1.0, 2.0)", (chat_id,))
        path = chat_db_path(chat_id, self.store.directory)
        remove_db_files(path)
        conn = inspect_connect(path)
        try:
            # Build the database as the pre-attachments migrations left
            # it: usage column present, no attachments column.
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
                # ALTER TABLE ADD COLUMN appends, so the later
                # subagent-run scoping column sits last.
                cols = [r[1] for r in conn.execute("PRAGMA table_info(messages)")]
                self.assertEqual(cols, ["seq", "role", "content", "tool_calls",
                                        "tool_call_id", "created", "usage",
                                        "attachments", "subagent_run_id"])
                raw = conn.execute(
                    "SELECT attachments FROM messages").fetchone()[0]
                self.assertIsNone(raw)  # no backfill
            finally:
                conn.close()
            # Old message readable unchanged; no attachments key.
            self.assertEqual(len(messages), 1)
            self.assertEqual(messages[0]["content"], "old message")
            self.assertNotIn("attachments", messages[0])
            # The upgraded database still accepts attachment writes.
            stored = store.add_message(
                chat_id, "user", "new",
                attachments=[{"name": "a.png", "mime": "image/png",
                              "data": "AAA="}])
            self.assertEqual(stored["attachments"][0]["name"], "a.png")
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
                # Migration 0002 added the nullable ``usage`` column;
                # the attachments migration appends ``attachments`` last.
                # ALTER TABLE ADD COLUMN appends, so the later
                # subagent-run scoping column sits last.
                cols = [r[1] for r in conn.execute("PRAGMA table_info(messages)")]
                self.assertEqual(cols, ["seq", "role", "content", "tool_calls",
                                        "tool_call_id", "created", "usage",
                                        "attachments", "subagent_run_id"])
                # Migration 0003 added the compactions table;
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
