#!/usr/bin/env python3
"""Step-up migration tests for the subagent-run CATALOGUE column additions.

Each newer catalogue change (report/error, interruptions, tool_call_id,
label, and workspace columns on ``subagent_runs``) is tested against a
database built exactly as the PREVIOUS version left it (AGENTS.md
step-up requirement): old rows intact, new schema usable through the
store's own connect path. A fresh-DB test would run all migrations
from 0 and pass silently on a missing registration.

The original ``subagent_runs`` table step-up test (catalogue version 6)
lives in ``test_chats_subagent_catalogue_migrations.py``; per-chat
database step-up tests live in
``test_chats_subagent_chat_db_migrations.py``.

Run with:  python -m pytest test_chats_subagent_catalogue_columns_migrations.py
"""

import os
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


sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# The tree root hosts the shared helper modules; the per-file
# discover run only puts this subfolder on sys.path.
from chats_helpers import (  # noqa: E402
    ChatStore,
    ChatTemplateMixin,
    get_schema,
    inspect_connect,
    remove_db_files,
)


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
                self.assertIn("interruptions", cols)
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


class SubagentToolCallIdColumnStepUpTest(ChatTemplateMixin, unittest.TestCase):
    """Catalogue at version 12 steps up with the tool_call_id column."""

    def test_v12_catalogue_gains_tool_call_id_column(self):
        self.store.close()
        remove_db_files(self.catalogue)
        # Build the catalogue exactly as migration 12 left it: the
        # interruptions counter present, tool_call_id absent,
        # user_version = 12.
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
                error TEXT,
                interruptions INTEGER NOT NULL DEFAULT 0
            )""")
            conn.execute("INSERT INTO chats (id, title, created, updated, "
                         "position) VALUES ('c1', 'Existing', 1.0, 1.0, 1.0)")
            # A pre-existing row predating the column must survive.
            conn.execute("INSERT INTO subagent_runs (id, chat_id, brief, "
                         "status, started) VALUES ('old1', 'c1', 'brief', "
                         "'running', 1.0)")
            conn.execute("PRAGMA user_version = 12")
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
                self.assertIn("tool_call_id", cols)
                # The pre-existing row reads back with a NULL call id.
                old = store.get_subagent_run("old1")
                self.assertEqual(old["tool_call_id"], None)
            finally:
                conn.close()
            # The column is usable through the store: a new run
            # carries the call id it parks on.
            run = store.create_subagent_run("c1", "brief",
                                            tool_call_id="call-1")
            self.assertEqual(run["tool_call_id"], "call-1")
            self.assertEqual(store.get_subagent_run(run["id"])
                             ["tool_call_id"], "call-1")
        finally:
            store.close()


class SubagentLabelColumnStepUpTest(ChatTemplateMixin, unittest.TestCase):
    """Catalogue at version 13 steps up with the label column."""

    def test_v13_catalogue_gains_label_column(self):
        self.store.close()
        remove_db_files(self.catalogue)
        # Build the catalogue exactly as migration 13 left it: the
        # tool_call_id column present, label absent, user_version = 13.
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
                error TEXT,
                interruptions INTEGER NOT NULL DEFAULT 0,
                tool_call_id TEXT
            )""")
            conn.execute("INSERT INTO chats (id, title, created, updated, "
                         "position) VALUES ('c1', 'Existing', 1.0, 1.0, 1.0)")
            # A pre-existing row predating the column must survive.
            conn.execute("INSERT INTO subagent_runs (id, chat_id, brief, "
                         "status, started) VALUES ('old1', 'c1', 'brief', "
                         "'running', 1.0)")
            conn.execute("PRAGMA user_version = 13")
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
                self.assertIn("label", cols)
                # The pre-existing row reads back with a NULL label.
                old = store.get_subagent_run("old1")
                self.assertEqual(old["label"], None)
            finally:
                conn.close()
            # The column is usable through the store: a new run
            # carries its parent-supplied label.
            run = store.create_subagent_run("c1", "brief", label="audit")
            self.assertEqual(run["label"], "audit")
            self.assertEqual(store.get_subagent_run(run["id"])["label"],
                             "audit")
            # A run created without a label keeps NULL.
            plain = store.create_subagent_run("c1", "brief")
            self.assertEqual(plain["label"], None)
        finally:
            store.close()
class SubagentWorkspaceColumnStepUpTest(ChatTemplateMixin, unittest.TestCase):
    """Catalogue at version 17 steps up with the workspace column."""

    def test_v17_catalogue_gains_workspace_column(self):
        self.store.close()
        remove_db_files(self.catalogue)
        # Build the catalogue exactly as migration 17 left it: every
        # column through the label migration present (plus the chats
        # status enum from migrations 16/17), workspace absent,
        # user_version = 17.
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
                status TEXT NOT NULL DEFAULT 'live'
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
                error TEXT,
                interruptions INTEGER NOT NULL DEFAULT 0,
                tool_call_id TEXT,
                label TEXT
            )""")
            conn.execute("INSERT INTO chats (id, title, created, updated, "
                         "position) VALUES ('c1', 'Existing', 1.0, 1.0, 1.0)")
            # A pre-existing row predating the column must survive.
            conn.execute("INSERT INTO subagent_runs (id, chat_id, brief, "
                         "status, started) VALUES ('old1', 'c1', 'brief', "
                         "'running', 1.0)")
            conn.execute("PRAGMA user_version = 17")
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
                self.assertIn("workspace", cols)
                # The pre-existing row reads back with a NULL scope.
                old = store.get_subagent_run("old1")
                self.assertEqual(old["workspace"], None)
            finally:
                conn.close()
            # The column is usable through the store: a new run carries
            # its mandatory per-spawn workspace path.
            ws = os.path.join(self.tmpdir, "scope")
            os.makedirs(ws, exist_ok=True)
            run = store.create_subagent_run("c1", "brief",
                                            workspace=str(ws))
            self.assertEqual(run["workspace"], str(ws))
            self.assertEqual(store.get_subagent_run(run["id"])["workspace"],
                             str(ws))
            # A run created without a workspace keeps NULL (legacy
            # reader path).
            plain = store.create_subagent_run("c1", "brief")
            self.assertEqual(plain["workspace"], None)
        finally:
            store.close()
