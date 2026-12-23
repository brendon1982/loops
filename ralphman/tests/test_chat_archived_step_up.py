#!/usr/bin/env python3
"""Migration step-up test for the chat archive column.

A catalogue stamped at the version *before* the ``archived`` column
migration steps up with it: the column exists with DEFAULT 0, existing
rows are backfilled as not-archived, and the store reads them through
its own connect path. Kept separate from
``test_chats_store_migrations`` (per-area split, mirroring the
subagent-catalogue step-up module).

Run with:  python -m unittest ralphman.tests.test_chat_archived_step_up -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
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
    get_schema,
    inspect_connect,
    remove_db_files,
)


class ArchivedColumnStepUpTest(ChatTemplateMixin, unittest.TestCase):
    """A catalogue at the pre-archived version gains the column."""

    def test_pre_archived_catalogue_gains_archived_column(self):
        self.store.close()
        remove_db_files(self.catalogue)
        # Build the catalogue exactly as the migration before the
        # archived column left it: scoped_root present, archived absent,
        # user_version one below the archived migration.
        schema = get_schema("chats")
        previous = schema.latest_version - 1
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
            conn.execute("PRAGMA user_version = %d" % previous)
            conn.commit()
        finally:
            conn.close()
        store = ChatStore(self.catalogue)
        try:
            conn = inspect_connect(self.catalogue)
            try:
                self.assertEqual(get_schema("chats").current_version(conn),
                                 schema.latest_version)
                cols = [r[1] for r in conn.execute("PRAGMA table_info(chats)")]
                # ALTER TABLE ADD COLUMN appends: archived sits last.
                self.assertEqual(cols[-1], "archived")
                # The pre-existing row is backfilled not-archived.
                row = conn.execute(
                    "SELECT archived FROM chats WHERE id='c1'").fetchone()
                self.assertEqual(row[0], 0)
            finally:
                conn.close()
            # The store reads the legacy row through its own connect path.
            self.assertEqual(store.get_chat("c1")["archived"], 0)
            self.assertEqual([c["id"] for c in store.list_chats()], ["c1"])
            # And the archive API round-trips on the migrated database.
            store.archive_chat("c1")
            self.assertEqual([c["id"] for c in store.list_chats()], [])
            self.assertEqual([c["id"] for c in store.list_archived_chats(10)],
                             ["c1"])
            store.unarchive_chat("c1")
            self.assertEqual([c["id"] for c in store.list_chats()], ["c1"])
        finally:
            store.close()


if __name__ == "__main__":
    unittest.main()
