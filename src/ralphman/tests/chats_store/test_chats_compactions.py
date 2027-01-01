#!/usr/bin/env python3
"""Compaction storage tests for the chat storage abstraction
(ralphman/chats/compactions.py): migration, record/list round-trips.

Split out of the former ``test_chats.py`` (goal: split by area).
Shared fixtures live in ``chats_helpers.py``.

Run with:  python -m unittest ralphman.tests.chats_store.test_chats_compactions -v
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
    ChatNotFoundError,
    ChatStore,
    ChatTemplateMixin,
    _table_ddl,
    chat_db_path,
    get_schema,
    inspect_connect,
    remove_db_files,
)


class CompactionStorageTest(ChatTemplateMixin, unittest.TestCase):
    """Compaction storage — migration, record/list round-trips."""

    # setUp/tearDown come from the shared template harness.

    def test_old_chat_database_gains_compactions_table(self):
        """A user_version-2 chat database migrates additively to current.

        The messages table is untouched (old messages readable
        unchanged) and the new ``compactions`` table starts empty.
        """
        self.store.close()
        chat_id = "legacy02"
        with self.store._catalogue() as conn:
            conn.execute("INSERT INTO chats (id, title, created, updated) "
                         "VALUES (?, 'Legacy', 1.0, 2.0)", (chat_id,))
        path = chat_db_path(chat_id, self.store.directory)
        remove_db_files(path)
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
                cols = [r[1] for r in conn.execute("PRAGMA table_info(messages)")]
                # ``subagent_run_id`` is appended by the later
                # subagent-run scoping migration.
                self.assertEqual(cols, ["seq", "role", "content", "tool_calls",
                                        "tool_call_id", "created", "usage",
                                        "attachments", "subagent_run_id"])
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


if __name__ == "__main__":
    unittest.main()
