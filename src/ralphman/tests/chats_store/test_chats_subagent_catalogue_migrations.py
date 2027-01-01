#!/usr/bin/env python3
"""Step-up migration test for the ``subagent_runs`` CATALOGUE table.

The catalogue change creating the ``subagent_runs`` table (catalogue
version 6) is tested against a database built exactly as the PREVIOUS
version left it (AGENTS.md step-up requirement): old rows intact, new
schema usable through the store's own connect path. A fresh-DB test
would run all migrations from 0 and pass silently on a missing
registration.

The newer per-column catalogue step-up tests live in
``test_chats_subagent_catalogue_columns_migrations.py``.

Per-chat database step-up tests live in
``test_chats_subagent_chat_db_migrations.py``.

Run with:  python -m unittest ralphman.tests.chats_store.test_chats_subagent_catalogue_migrations -v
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
    _table_ddl,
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

