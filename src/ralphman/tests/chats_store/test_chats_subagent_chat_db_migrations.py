#!/usr/bin/env python3
"""Step-up migration test for the subagent-run PER-CHAT schema additions.

Per-chat migrations 8/9 (the nullable ``subagent_run_id`` columns on
``messages`` and ``compactions``) are tested against a per-chat
database built exactly as the PREVIOUS version left it (AGENTS.md
step-up requirement): old rows intact, new schema usable through the
store's own connect path. A fresh-DB test would run all migrations
from 0 and pass silently on a missing registration.

Catalogue-table step-up tests live in
``test_chats_subagent_catalogue_migrations.py``.

Run with:  python -m unittest ralphman.tests.chats_store.test_chats_subagent_chat_db_migrations -v
"""

import sys
import unittest

sys.path.insert(0, sys.path[0])
# Per-module guards (network + chat-store flush), installed below.
from ralphman.shared import chat_store_guard, network_guard  # noqa: E402


def setUpModule():
    """Install both per-module guards (network + chat-store flush)."""
    network_guard.setUpModule()
    chat_store_guard.setUpModule()


def tearDownModule():
    """Uninstall both per-module guards; the store guard reports leaks."""
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()


import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# The tree root hosts the shared helper modules; the per-file
# discover run only puts this subfolder on sys.path.
from chats_helpers import (  # noqa: E402
    ChatStore,
    ChatTemplateMixin,
    chat_db_path,
    get_schema,
    inspect_connect,
    remove_db_files,
)


class SubagentColumnsPerChatStepUpTest(ChatTemplateMixin, unittest.TestCase):
    """Per-chat database at version 7 steps up with both run columns."""

    def test_v7_chat_database_gains_subagent_run_id_columns(self):
        self.store.close()
        chat_id = "legacy-sub"
        with self.store._catalogue() as conn:
            conn.execute("INSERT INTO chats (id, title, created, updated) "
                         "VALUES (?, 'Legacy', 1.0, 2.0)", (chat_id,))
        path = chat_db_path(chat_id, self.store.directory)
        remove_db_files(path)
        conn = inspect_connect(path)
        try:
            # Build the database exactly as migration 7 left it:
            # attachments on messages, the queue table, no run columns.
            conn.execute("""CREATE TABLE messages (
                seq INTEGER PRIMARY KEY AUTOINCREMENT,
                role TEXT NOT NULL,
                content TEXT NOT NULL DEFAULT '',
                tool_calls TEXT,
                tool_call_id TEXT,
                created REAL NOT NULL,
                usage TEXT,
                attachments TEXT
            )""")
            conn.execute("""CREATE TABLE compactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tool_call_ids TEXT NOT NULL,
                summary TEXT NOT NULL DEFAULT '',
                created REAL NOT NULL
            )""")
            conn.execute("""CREATE TABLE queued_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                text TEXT NOT NULL,
                attachments TEXT,
                created REAL NOT NULL
            )""")
            conn.execute("INSERT INTO messages (role, content, created) "
                         "VALUES ('user', 'old message', 1.0)")
            conn.execute("INSERT INTO compactions "
                         "(tool_call_ids, summary, created) "
                         "VALUES ('[\"c1\"]', 'old summary', 1.0)")
            conn.execute("PRAGMA user_version = 7")
            conn.commit()
        finally:
            conn.close()
        store = ChatStore(self.catalogue, journal_mode="OFF")
        try:
            # The database migrates lazily on connect; a plain read
            # triggers it before inspecting.
            messages = store.list_messages(chat_id)
            schema = get_schema("chat-messages")
            conn = inspect_connect(path)
            try:
                self.assertEqual(schema.current_version(conn),
                                 schema.latest_version)
                # ALTER TABLE ADD COLUMN appends: both run columns sit
                # last, in migration order.
                msg_cols = [r[1] for r in
                            conn.execute("PRAGMA table_info(messages)")]
                self.assertEqual(msg_cols[-1], "subagent_run_id")
                comp_cols = [r[1] for r in
                             conn.execute("PRAGMA table_info(compactions)")]
                self.assertEqual(comp_cols[-1], "subagent_run_id")
                # No backfill: the old rows carry NULL.
                raw = conn.execute(
                    "SELECT subagent_run_id FROM messages").fetchone()[0]
                self.assertIsNone(raw)
            finally:
                conn.close()
            # Old rows readable unchanged.
            self.assertEqual(len(messages), 1)
            self.assertEqual(messages[0]["content"], "old message")
            self.assertEqual(store.list_compactions(chat_id)[0]["summary"],
                             "old summary")
            # The new columns are usable: create a run for this chat and
            # append to its transcript.
            run = store.create_subagent_run(chat_id, "brief")
            stored = store.append_subagent_message(
                run["id"], "user", "run message")
            self.assertEqual(
                [m["content"] for m in
                 store.list_subagent_messages(run["id"])],
                ["run message"])
            self.assertEqual(stored["role"], "user")
            # The chat's own transcript still only carries the old row.
            self.assertEqual(store.list_messages(chat_id)[0]["content"],
                             "old message")
        finally:
            store.close()
