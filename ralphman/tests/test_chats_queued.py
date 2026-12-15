#!/usr/bin/env python3
"""Queued-message storage tests for the chat storage abstraction
(ralphman/chats/queued.py): enqueue/list/delete round-trips, ordering,
and the guarantee that queued items never appear in the transcript.

Shared fixtures live in ``chats_helpers.py``.

Run with:  python -m unittest ralphman.tests.test_chats_queued -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from chats_helpers import (  # noqa: E402
    ChatNotFoundError,
    ChatStore,
    ChatTemplateMixin,
    _table_ddl,
    chat_db_path,
    get_schema,
    inspect_connect,
)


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
            self.assertEqual(cols, ["id", "text", "created"])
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
