#!/usr/bin/env python3
"""Migration step-up test for the chat status enum.

A catalogue stamped at the version *before* the ``status`` column
migration steps up with it: the ``archived`` column is populated with a
mix of 0/1 rows, the new migrations backfill ``status`` from it
(archived rows become ``'archived'``, the rest stay ``'live'``), and the
superseded ``archived`` column is dropped. The store then reads the
migrated catalogue through its own connect path.

Kept separate from ``test_chats_store_migrations`` and
``test_chat_status`` (per-area split, mirroring the subagent-catalogue
step-up module).

Run with:  python -m unittest ralphman.tests.chat_engine.test_chat_status_step_up -v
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
    ChatStore,
    ChatTemplateMixin,
    get_schema,
    inspect_connect,
    remove_db_files,
)


class StatusColumnStepUpTest(ChatTemplateMixin, unittest.TestCase):
    """A catalogue at the pre-status version gains the enum, loses archived."""

    def test_pre_status_catalogue_backfills_status_and_drops_archived(self):
        self.store.close()
        remove_db_files(self.catalogue)
        # Build the catalogue exactly as the migration before the
        # status column left it: archived present with a mix of 0/1
        # rows, status absent, user_version one below the status
        # migration.
        # Stamp the schema one version below the status-column
        # migration: the legacy ``archived`` column is present, the
        # status migration has not run.
        schema = get_schema("chats")
        by_version = {m.version: m for m in schema.migrations}
        status_version = max(v for v, m in by_version.items()
                             if "status enum" in m.description)
        previous = status_version - 1
        conn = inspect_connect(self.catalogue)
        try:
            conn.execute("""CREATE TABLE chats (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                created REAL NOT NULL,
                updated REAL NOT NULL,
                classified INTEGER NOT NULL DEFAULT 0,
                position REAL,
                scoped_root TEXT,
                archived INTEGER NOT NULL DEFAULT 0
            )""")
            # The subagent_runs table exactly as migration 7 created it
            # (this stamp is past the subagent feature): every later
            # subagent column migration assumes it exists. The test
            # asserts chats-column state only; the table is inert here.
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
                error TEXT,
                interruptions INTEGER NOT NULL DEFAULT 0,
                tool_call_id TEXT,
                label TEXT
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
                         "position, archived) VALUES "
                         "('live1', 'Live One', 1.0, 1.0, 1.0, 0)")
            conn.execute("INSERT INTO chats (id, title, created, updated, "
                         "position, archived) VALUES "
                         "('gone1', 'Gone One', 2.0, 2.0, 2.0, 1)")
            conn.execute("INSERT INTO chats (id, title, created, updated, "
                         "position, archived) VALUES "
                         "('live2', 'Live Two', 3.0, 3.0, 3.0, 0)")
            conn.execute("INSERT INTO chats (id, title, created, updated, "
                         "position, archived) VALUES "
                         "('gone2', 'Gone Two', 4.0, 4.0, 4.0, 1)")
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
                # The superseded boolean is gone; the enum replaced it.
                self.assertNotIn("archived", cols)
                self.assertIn("status", cols)
                # The backfill maps each legacy row to the right status.
                rows = dict(conn.execute(
                    "SELECT id, status FROM chats").fetchall())
                self.assertEqual(rows, {"live1": "live", "live2": "live",
                                        "gone1": "archived",
                                        "gone2": "archived"})
            finally:
                conn.close()
            # The store reads the migrated rows through its own connect
            # path: only the live chats show in the live list.
            self.assertEqual(store.get_chat("gone1")["status"], "archived")
            self.assertEqual([c["id"] for c in store.list_chats()],
                             ["live1", "live2"])
            self.assertEqual([r["id"] for r in store.list_archived_chats(10)],
                             ["gone2", "gone1"])
            # And the status API round-trips on the migrated database.
            store.set_status("live1", "do_later")
            self.assertEqual([c["id"] for c in store.list_chats()],
                             ["live2"])
            store.set_status("live1", "live")
            self.assertEqual([c["id"] for c in store.list_chats()],
                             ["live1", "live2"])
        finally:
            store.close()


if __name__ == "__main__":
    unittest.main()
