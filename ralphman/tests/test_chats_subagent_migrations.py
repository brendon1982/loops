#!/usr/bin/env python3
"""Step-up migration tests for the subagent-run schema additions.

Two schema changes ship in the same landing: catalogue migration 7
(``subagent_runs`` table) and per-chat migrations 8/9 (the nullable
``subagent_run_id`` columns on ``messages`` and ``compactions``). A
fresh-DB test would run all migrations from 0 and pass silently on a
missing registration, so each change is tested against a database
built exactly as the PREVIOUS version left it (AGENTS.md step-up
requirement): old rows intact, new schema usable through the store's
own connect path.

Run with:  python -m unittest ralphman.tests.test_chats_subagent_migrations -v
"""

import sys
import unittest

sys.path.insert(0, sys.path[0])
# Per-module guards (network + chat-store flush), installed below.
from shared import chat_store_guard, network_guard  # noqa: E402


def setUpModule():
    """Install both per-module guards (network + chat-store flush)."""
    network_guard.setUpModule()
    chat_store_guard.setUpModule()


def tearDownModule():
    """Uninstall both per-module guards; the store guard reports leaks."""
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()


from chats_helpers import (  # noqa: E402
    ChatStore,
    ChatTemplateMixin,
    _table_ddl,
    chat_db_path,
    get_schema,
    inspect_connect,
    remove_db_files,
)


class SubagentRunsCatalogueStepUpTest(ChatTemplateMixin, unittest.TestCase):
    """Catalogue at version 6 steps up with the subagent_runs table."""

    def test_v6_catalogue_gains_subagent_runs_table(self):
        self.store.close()
        remove_db_files(self.catalogue)
        # Build the catalogue exactly as migration 6 left it: no
        # subagent_runs table, user_version = 6.
        conn = inspect_connect(self.catalogue)
        try:
            conn.execute("""CREATE TABLE chats (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                created REAL NOT NULL,
                updated REAL NOT NULL,
                classified INTEGER NOT NULL DEFAULT 0,
                position REAL,
                scoped_root TEXT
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
            conn.execute("PRAGMA user_version = 6")
            conn.commit()
        finally:
            conn.close()
        store = ChatStore(self.catalogue, journal_mode="OFF")
        try:
            schema = get_schema("chats")
            conn = inspect_connect(self.catalogue)
            try:
                self.assertEqual(schema.current_version(conn),
                                 schema.latest_version)
                self.assertIsNotNone(_table_ddl(conn, "subagent_runs"))
                # The pre-existing row survived the migration untouched.
                row = conn.execute(
                    "SELECT title FROM chats WHERE id='c1'").fetchone()
                self.assertEqual(row[0], "Existing")
            finally:
                conn.close()
            # The new table is usable through the store's own path.
            run = store.create_subagent_run("c1", "brief")
            self.assertEqual(run["status"], "running")
            self.assertEqual(
                [r["id"] for r in store.list_subagent_runs("c1")],
                [run["id"]])
        finally:
            store.close()


class SubagentReportErrorColumnsStepUpTest(ChatTemplateMixin, unittest.TestCase):
    """Catalogue at version 10 steps up with the error column."""

    def test_v10_catalogue_gains_error_column(self):
        self.store.close()
        remove_db_files(self.catalogue)
        # Build the catalogue exactly as migration 10 left it: report
        # present, error absent, user_version = 10.
        conn = inspect_connect(self.catalogue)
        try:
            conn.execute("""CREATE TABLE chats (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                created REAL NOT NULL,
                updated REAL NOT NULL,
                classified INTEGER NOT NULL DEFAULT 0,
                position REAL,
                scoped_root TEXT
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
            conn.execute("""CREATE TABLE subagent_runs (
                id TEXT PRIMARY KEY,
                chat_id TEXT NOT NULL,
                brief TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'running',
                iterations INTEGER NOT NULL DEFAULT 0,
                tokens_in INTEGER NOT NULL DEFAULT 0,
                tokens_out INTEGER NOT NULL DEFAULT 0,
                started REAL NOT NULL,
                finished REAL,
                report TEXT
            )""")
            conn.execute("INSERT INTO chats (id, title, created, updated, "
                         "position) VALUES ('c1', 'Existing', 1.0, 1.0, 1.0)")
            conn.execute("PRAGMA user_version = 10")
            conn.commit()
        finally:
            conn.close()
        store = ChatStore(self.catalogue, journal_mode="OFF")
        try:
            schema = get_schema("chats")
            conn = inspect_connect(self.catalogue)
            try:
                self.assertEqual(schema.current_version(conn),
                                 schema.latest_version)
                cols = [r[1] for r in
                        conn.execute("PRAGMA table_info(subagent_runs)")]
                self.assertIn("error", cols)
            finally:
                conn.close()
            # The new column is usable through the store: a failed run
            # carries its error text.
            run = store.create_subagent_run("c1", "brief")
            stored = store.update_subagent_run_status(
                run["id"], "failed", error="model crashed")
            self.assertEqual(stored["error"], "model crashed")
            self.assertEqual(stored["status"], "failed")
        finally:
            store.close()


class SubagentInterruptionsColumnStepUpTest(ChatTemplateMixin, unittest.TestCase):
    """Catalogue at version 11 steps up with the interruptions counter."""

    def test_v11_catalogue_gains_interruptions_column(self):
        self.store.close()
        remove_db_files(self.catalogue)
        # Build the catalogue exactly as migration 11 left it: report
        # and error present, interruptions absent, user_version = 11.
        conn = inspect_connect(self.catalogue)
        try:
            conn.execute("""CREATE TABLE chats (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                created REAL NOT NULL,
                updated REAL NOT NULL,
                classified INTEGER NOT NULL DEFAULT 0,
                position REAL,
                scoped_root TEXT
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
            conn.execute("""CREATE TABLE subagent_runs (
                id TEXT PRIMARY KEY,
                chat_id TEXT NOT NULL,
                brief TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'running',
                iterations INTEGER NOT NULL DEFAULT 0,
                tokens_in INTEGER NOT NULL DEFAULT 0,
                tokens_out INTEGER NOT NULL DEFAULT 0,
                started REAL NOT NULL,
                finished REAL,
                report TEXT,
                error TEXT
            )""")
            # An old run row predating the counter column: it must
            # survive the migration untouched.
            conn.execute("INSERT INTO chats (id, title, created, updated, "
                         "position) VALUES ('c1', 'Existing', 1.0, 1.0, 1.0)")
            conn.execute("INSERT INTO subagent_runs (id, chat_id, brief, "
                         "status, started) VALUES ('old1', 'c1', 'brief', "
                         "'running', 1.0)")
            conn.execute("PRAGMA user_version = 11")
            conn.commit()
        finally:
            conn.close()
        store = ChatStore(self.catalogue, journal_mode="OFF")
        try:
            schema = get_schema("chats")
            conn = inspect_connect(self.catalogue)
            try:
                self.assertEqual(schema.current_version(conn),
                                 schema.latest_version)
                cols = [r[1] for r in
                        conn.execute("PRAGMA table_info(subagent_runs)")]
                self.assertEqual(cols[-1], "interruptions")  # latest-added
                self.assertIn("error", cols)
                # The pre-existing row survived with the DEFAULT counter.
                row = conn.execute(
                    "SELECT interruptions FROM subagent_runs "
                    "WHERE id='old1'").fetchone()
                self.assertEqual(row[0], 0)
            finally:
                conn.close()
            # The counter is usable through the store's own API.
            run = store.create_subagent_run("c1", "brief")
            self.assertEqual(run["interruptions"], 0)
            self.assertEqual(store.note_subagent_interruption(run["id"]), 1)
            self.assertEqual(store.note_subagent_interruption(run["id"]), 2)
            # The old row keeps reading cleanly through the store.
            old = store.get_subagent_run("old1")
            self.assertEqual(old["status"], "running")
            self.assertEqual(old["interruptions"], 0)
        finally:
            store.close()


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
