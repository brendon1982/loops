#!/usr/bin/env python3
"""Queued-message storage tests for the chat storage abstraction
(ralphman/chats/queued.py): enqueue/list/delete round-trips, ordering,
and the guarantee that queued items never appear in the transcript.

Shared fixtures live in ``chats_helpers.py``.

Run with:  python -m unittest ralphman.tests.chats_store.test_chats_queued -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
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


from chats_helpers import (  # noqa: E402
    ChatNotFoundError,
    ChatStore,
    ChatTemplateMixin,
    _table_ddl,
    chat_db_path,
    get_schema,
    inspect_connect,
    remove_db_files,
)
# Package-qualified: the store built by ``chats_helpers`` is
# ``ralphman.chats``; its ``QueueFullError`` is the one ``assertRaises``
# must catch (a flat ``chats`` twin would be a distinct class object).
from ralphman.chats.queued import QUEUE_DEPTH_CAP, QueueFullError  # noqa: E402


class QueuedMessageStorageTest(ChatTemplateMixin, unittest.TestCase):
    """Per-chat queued messages: storage, ordering, deletion, isolation."""

    # setUp/tearDown come from the shared template harness.

    def test_fresh_chat_database_has_queued_messages_table(self):
        """A fresh per-chat database includes the ``queued_messages`` table."""
        chat_id = self.store.create_chat("A")["id"]
        # Touch the per-chat database so it exists.
        self.store.list_messages(chat_id)
        path = chat_db_path(chat_id, self.store.directory)
        schema = get_schema("chat-messages")
        conn = inspect_connect(path)
        try:
            self.assertEqual(schema.current_version(conn),
                             schema.latest_version)
            self.assertIsNotNone(_table_ddl(conn, "queued_messages"))
            cols = [r[1] for r in conn.execute(
                "PRAGMA table_info(queued_messages)")]
            self.assertEqual(cols, ["id", "text", "created",
                                    "attachments"])
        finally:
            conn.close()

    def test_enqueue_and_list_round_trip(self):
        chat_id = self.store.create_chat("A")["id"]
        record = self.store.enqueue(chat_id, "hello queue")
        self.assertIsInstance(record["id"], int)
        self.assertEqual(record["text"], "hello queue")
        self.assertGreater(record["created"], 0)
        listed = self.store.list_queued(chat_id)
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0]["id"], record["id"])
        self.assertEqual(listed[0]["text"], "hello queue")

    def test_list_queued_preserves_insertion_order(self):
        chat_id = self.store.create_chat("A")["id"]
        first = self.store.enqueue(chat_id, "first")
        second = self.store.enqueue(chat_id, "second")
        third = self.store.enqueue(chat_id, "third")
        listed = self.store.list_queued(chat_id)
        self.assertEqual([q["id"] for q in listed],
                         [first["id"], second["id"], third["id"]])
        self.assertEqual([q["text"] for q in listed],
                         ["first", "second", "third"])

    def test_delete_one_keeps_the_others(self):
        chat_id = self.store.create_chat("A")["id"]
        first = self.store.enqueue(chat_id, "keep")
        second = self.store.enqueue(chat_id, "drop")
        third = self.store.enqueue(chat_id, "keep too")
        self.assertTrue(self.store.delete_queued(chat_id, second["id"]))
        listed = self.store.list_queued(chat_id)
        self.assertEqual([q["id"] for q in listed],
                         [first["id"], third["id"]])
        self.assertEqual([q["text"] for q in listed], ["keep", "keep too"])

    def test_delete_nonexistent_id_returns_false(self):
        chat_id = self.store.create_chat("A")["id"]
        self.store.enqueue(chat_id, "one")
        self.assertFalse(self.store.delete_queued(chat_id, 999999))
        # The existing item is untouched.
        self.assertEqual(len(self.store.list_queued(chat_id)), 1)

    def test_delete_id_from_another_chat_returns_false(self):
        a = self.store.create_chat("A")["id"]
        b = self.store.create_chat("B")["id"]
        record = self.store.enqueue(a, "in A")
        self.assertFalse(self.store.delete_queued(b, record["id"]))
        self.assertEqual(len(self.store.list_queued(a)), 1)

    def test_enqueue_with_attachments_round_trip(self):
        # Queued attachments persist in the same JSON format as
        # ``messages.attachments`` ({name, mime, base64 data} dicts).
        chat_id = self.store.create_chat("A")["id"]
        attachments = [{"name": "a.png", "mime": "image/png",
                        "data": "iVBORw0"}]
        record = self.store.enqueue(chat_id, "with image", attachments)
        listed = self.store.list_queued(chat_id)
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0]["id"], record["id"])
        self.assertEqual(listed[0]["attachments"], attachments)
        # The raw column carries the same JSON blob the messages table
        # uses for its attachments column.
        path = chat_db_path(chat_id, self.store.directory)
        conn = inspect_connect(path)
        try:
            row = conn.execute(
                "SELECT attachments FROM queued_messages").fetchone()
            import json
            self.assertEqual(json.loads(row[0]), attachments)
        finally:
            conn.close()

    def test_enqueue_without_attachments_records_none(self):
        # A text-only queued item stores NULL in the column and the
        # record carries ``attachments: None`` (the stored transcript
        # carries no ``attachments`` key; the queue payload always has
        # it so the strip can branch on it safely).
        chat_id = self.store.create_chat("A")["id"]
        record = self.store.enqueue(chat_id, "text only")
        self.assertIsNone(record["attachments"])
        listed = self.store.list_queued(chat_id)
        self.assertIsNone(listed[0]["attachments"])
        # The empty-list normalisation matches add_message's posture.
        record = self.store.enqueue(chat_id, "empty list", [])
        self.assertIsNone(record["attachments"])

    def test_queued_attachments_survive_a_new_store_instance(self):
        chat_id = self.store.create_chat("A")["id"]
        attachments = [{"name": "b.jpg", "mime": "image/jpeg",
                        "data": "/9j/4AA"}]
        self.store.enqueue(chat_id, "persisted image", attachments)
        self.store.close()
        store = ChatStore(self.catalogue,
                          journal_mode=self.template_journal_mode)
        try:
            listed = store.list_queued(chat_id)
            self.assertEqual(len(listed), 1)
            self.assertEqual(listed[0]["attachments"], attachments)
        finally:
            store.close()

    def test_legacy_queued_row_without_column_migrates(self):
        # An existing chat database predating the attachments column:
        # the per-chat migration adds it via ALTER and the row reads
        # back as ``attachments: None``.
        chat_id = self.store.create_chat("A")["id"]
        self.store.list_messages(chat_id)  # ensure the per-chat DB exists
        path = chat_db_path(chat_id, self.store.directory)
        # Rebuild the table the way a pre-migration DB looks:
        # ``queued_messages`` without the attachments column, with one
        # row already queued (version 0 like the old bootstrap).
        conn = inspect_connect(path)
        try:
            conn.execute("DROP TABLE IF EXISTS queued_messages")
            # Recreate it exactly as migration 6 left it: the
            # attachments column is absent again so migration 7 must
            # re-add it.
            conn.execute("""CREATE TABLE queued_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    text TEXT NOT NULL,
                    created REAL NOT NULL
                )""")
            # The db was stamped by the full current schema before this
            # rebuild, so ``messages``/``compactions`` still carry the
            # subagent-run scoping columns. Rebuild them in their
            # pre-subagent-run shape too, keeping one pre-existing
            # message row: the later scoping migrations (8/9) must then
            # add the column to these rebuilt tables as well, not die
            # on "duplicate column name" against the current-shape ones.
            conn.execute("DROP TABLE IF EXISTS messages")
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
            conn.execute(
                "INSERT INTO messages (role, content, created) "
                "VALUES ('user', 'legacy message', 1.0)")
            conn.execute("DROP TABLE IF EXISTS compactions")
            conn.execute("""CREATE TABLE compactions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tool_call_ids TEXT NOT NULL,
                    summary TEXT NOT NULL DEFAULT '',
                    created REAL NOT NULL
                )""")
            # Stamp the version the queued-table migration itself set
            # (migration 6), so the reopen actually runs the attachments
            # migration (7) and the later scoping migrations (8/9)
            # instead of skipping an already-stamped DB.
            conn.execute("PRAGMA user_version = 5")
            conn.execute(
                "INSERT INTO queued_messages (text, created) "
                "VALUES ('legacy', 1.0)")
            conn.commit()
        finally:
            conn.close()
        # Re-open through the store: the migration re-adds the column.
        self.store.close()
        store = ChatStore(self.catalogue,
                          journal_mode=self.template_journal_mode)
        try:
            listed = store.list_queued(chat_id)
            self.assertEqual(len(listed), 1)
            self.assertEqual(listed[0]["text"], "legacy")
            self.assertIsNone(listed[0]["attachments"])
        finally:
            store.close()

    def test_queued_items_never_appear_in_list_messages(self):
        chat_id = self.store.create_chat("A")["id"]
        self.store.enqueue(chat_id, "queued text")
        self.store.add_message(chat_id, "user", "transcript text")
        listed = self.store.list_messages(chat_id)
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0]["content"], "transcript text")
        self.assertEqual(len(self.store.list_queued(chat_id)), 1)

    def test_queued_items_are_per_chat(self):
        a = self.store.create_chat("A")["id"]
        b = self.store.create_chat("B")["id"]
        self.store.enqueue(a, "in A")
        self.assertEqual(self.store.list_queued(b), [])
        self.assertEqual(len(self.store.list_queued(a)), 1)

    def test_queued_items_survive_a_new_store_instance(self):
        chat_id = self.store.create_chat("A")["id"]
        self.store.enqueue(chat_id, "persisted")
        self.store.close()
        store = ChatStore(self.catalogue,
                          journal_mode=self.template_journal_mode)
        try:
            listed = store.list_queued(chat_id)
            self.assertEqual(len(listed), 1)
            self.assertEqual(listed[0]["text"], "persisted")
        finally:
            store.close()

    def test_enqueue_respects_queue_depth_cap(self):
        # Boundary: the first QUEUE_DEPTH_CAP enqueues succeed; the
        # (cap + 1)th raises QueueFullError and nothing is stored.
        chat_id = self.store.create_chat("A")["id"]
        for index in range(QUEUE_DEPTH_CAP):
            record = self.store.enqueue(chat_id, "item %d" % index)
            self.assertEqual(record["text"], "item %d" % index)
        self.assertEqual(len(self.store.list_queued(chat_id)),
                         QUEUE_DEPTH_CAP)
        with self.assertRaises(QueueFullError):
            self.store.enqueue(chat_id, "one too many")
        # The rejected enqueue stored nothing.
        self.assertEqual(len(self.store.list_queued(chat_id)),
                         QUEUE_DEPTH_CAP)

    def test_enqueue_after_deleting_frees_cap_slot(self):
        # The cap counts current rows: freeing a slot lets a new
        # enqueue through even though the cap was reached before.
        chat_id = self.store.create_chat("A")["id"]
        records = [self.store.enqueue(chat_id, "item %d" % index)
                   for index in range(QUEUE_DEPTH_CAP)]
        with self.assertRaises(QueueFullError):
            self.store.enqueue(chat_id, "blocked")
        self.store.delete_queued(chat_id, records[0]["id"])
        record = self.store.enqueue(chat_id, "unblocked")
        self.assertEqual(record["text"], "unblocked")
        self.assertEqual(len(self.store.list_queued(chat_id)),
                         QUEUE_DEPTH_CAP)

    def test_queued_count(self):
        # The list-endpoint count: 0 for an empty queue, the row count
        # after enqueues, and 0 when the per-chat database does not
        # exist yet (the chat was never touched).
        chat_id = self.store.create_chat("A")["id"]
        self.assertEqual(self.store.queued_count(chat_id), 0)
        fresh_id = self.store.create_chat("B")["id"]
        self.assertEqual(self.store.queued_count(fresh_id), 0)
        self.store.enqueue(chat_id, "one")
        self.store.enqueue(chat_id, "two")
        self.assertEqual(self.store.queued_count(chat_id), 2)
        listed = self.store.list_queued(chat_id)
        self.store.delete_queued(chat_id, listed[0]["id"])
        self.assertEqual(self.store.queued_count(chat_id), 1)

    def test_queued_count_unknown_chat_raises(self):
        with self.assertRaises(ChatNotFoundError):
            self.store.queued_count("nope")

    def test_queued_count_migrates_stale_database(self):
        """A chat database predating the queue schema migrates on count.

        The count must go through the store's normal connect path: a
        raw connection would skip the per-chat migration and raise
        "no such table: queued_messages" against a database that
        predates the queue schema.
        """
        self.store.close()
        chat_id = "staleque"
        with self.store._catalogue() as conn:
            conn.execute("INSERT INTO chats (id, title, created, updated) "
                         "VALUES (?, 'Stale', 1.0, 2.0)", (chat_id,))
        path = chat_db_path(chat_id, self.store.directory)
        remove_db_files(path)
        # Build a database from just before the queue schema existed:
        # run every migration up to (not including) the one that
        # creates ``queued_messages``.
        conn = inspect_connect(path)
        try:
            schema = get_schema("chat-messages")
            queued = [m for m in schema.migrations
                      if m.description == "create queued_messages table"]
            self.assertEqual(len(queued), 1)
            cutoff = queued[0].version
            for m in schema.migrations:
                if m.version >= cutoff:
                    break
                conn.execute("PRAGMA user_version = %d" % m.version)
                m.func(conn)
            conn.commit()
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0],
                             cutoff - 1)
            self.assertIsNone(_table_ddl(conn, "queued_messages"))
        finally:
            conn.close()
        store = ChatStore(self.catalogue)
        try:
            # The count migrates the database on connect instead of
            # failing with "no such table".
            self.assertEqual(store.queued_count(chat_id), 0)
            schema = get_schema("chat-messages")
            conn = inspect_connect(path)
            try:
                self.assertEqual(schema.current_version(conn),
                                 schema.latest_version)
                self.assertIsNotNone(_table_ddl(conn, "queued_messages"))
            finally:
                conn.close()
            # And the migrated queue accepts writes and reads back.
            store.enqueue(chat_id, "after upgrade")
            self.assertEqual(store.queued_count(chat_id), 1)
        finally:
            store.close()

    def test_queued_unknown_chat_raises(self):
        with self.assertRaises(ChatNotFoundError):
            self.store.enqueue("nope", "text")
        with self.assertRaises(ChatNotFoundError):
            self.store.list_queued("nope")
        with self.assertRaises(ChatNotFoundError):
            self.store.delete_queued("nope", 1)

    def test_delete_chat_removes_queued_messages_with_database(self):
        chat_id = self.store.create_chat("A")["id"]
        self.store.enqueue(chat_id, "gone with the chat")
        self.store.delete_chat(chat_id)
        with self.assertRaises(ChatNotFoundError):
            self.store.list_queued(chat_id)


if __name__ == "__main__":
    unittest.main()
