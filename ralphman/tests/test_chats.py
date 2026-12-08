#!/usr/bin/env python3
"""Unit tests for the chat storage abstraction (ralphman/chats.py).

Run with:  python -m unittest ralphman.tests.test_chats -v
"""

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from chats import ChatNotFoundError, ChatStore, chat_db_path  # noqa: E402


class ChatStoreTest(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.catalogue = os.path.join(self.tmpdir, "chats.db")
        self.store = ChatStore(self.catalogue)

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    # -- catalogue ---------------------------------------------------------

    def test_new_store_has_no_chats(self):
        self.assertEqual(self.store.list_chats(), [])

    def test_create_chat_adds_catalogue_entry(self):
        chat = self.store.create_chat("First")
        self.assertTrue(chat["id"])
        self.assertEqual(chat["title"], "First")
        chats = self.store.list_chats()
        self.assertEqual(len(chats), 1)
        self.assertEqual(chats[0]["id"], chat["id"])
        self.assertEqual(chats[0]["title"], "First")

    def test_create_chat_default_title(self):
        chat = self.store.create_chat()
        self.assertTrue(chat["title"].startswith("Chat "))

    def test_create_chat_blank_title_falls_back(self):
        chat = self.store.create_chat("   ")
        self.assertTrue(chat["title"].startswith("Chat "))

    def test_list_chats_is_oldest_first(self):
        first = self.store.create_chat("A")
        second = self.store.create_chat("B")
        chats = self.store.list_chats()
        self.assertEqual([c["id"] for c in chats], [first["id"], second["id"]])

    def test_get_chat_returns_record(self):
        chat = self.store.create_chat("Find me")
        found = self.store.get_chat(chat["id"])
        self.assertEqual(found["title"], "Find me")

    def test_get_unknown_chat_raises(self):
        with self.assertRaises(ChatNotFoundError):
            self.store.get_chat("nope")

    def test_rename_chat(self):
        chat = self.store.create_chat("Old")
        renamed = self.store.rename_chat(chat["id"], "New")
        self.assertEqual(renamed["title"], "New")

    def test_rename_to_blank_raises(self):
        chat = self.store.create_chat("Old")
        with self.assertRaises(ValueError):
            self.store.rename_chat(chat["id"], "  ")

    def test_delete_chat_removes_catalogue_entry(self):
        chat = self.store.create_chat("Doomed")
        self.store.delete_chat(chat["id"])
        self.assertEqual(self.store.list_chats(), [])
        with self.assertRaises(ChatNotFoundError):
            self.store.get_chat(chat["id"])

    def test_delete_unknown_chat_raises(self):
        with self.assertRaises(ChatNotFoundError):
            self.store.delete_chat("nope")

    def test_catalogue_is_sqlite(self):
        self.store.create_chat("x")
        with open(self.catalogue, "rb") as fh:
            self.assertEqual(fh.read(16), b"SQLite format 3\x00")

    def test_each_chat_has_its_own_database(self):
        a = self.store.create_chat("A")
        b = self.store.create_chat("B")
        self.assertNotEqual(chat_db_path(a["id"], self.store.directory),
                            chat_db_path(b["id"], self.store.directory))
        self.assertTrue(os.path.isfile(chat_db_path(a["id"], self.store.directory)))
        self.assertTrue(os.path.isfile(chat_db_path(b["id"], self.store.directory)))

    def test_delete_chat_removes_its_database(self):
        chat = self.store.create_chat("A")
        path = chat_db_path(chat["id"], self.store.directory)
        self.assertTrue(os.path.isfile(path))
        self.store.delete_chat(chat["id"])
        self.assertFalse(os.path.isfile(path))

    # -- messages -----------------------------------------------------------

    def test_new_chat_has_no_messages(self):
        chat = self.store.create_chat()
        self.assertEqual(self.store.list_messages(chat["id"]), [])

    def test_add_message_returns_stored_message(self):
        chat = self.store.create_chat()
        message = self.store.add_message(chat["id"], "user", "hello")
        self.assertEqual(message["role"], "user")
        self.assertEqual(message["content"], "hello")
        self.assertEqual(message["seq"], 1)

    def test_messages_are_ordered_oldest_first(self):
        chat = self.store.create_chat()
        self.store.add_message(chat["id"], "user", "one")
        self.store.add_message(chat["id"], "assistant", "two")
        self.store.add_message(chat["id"], "user", "three")
        messages = self.store.list_messages(chat["id"])
        self.assertEqual([m["content"] for m in messages],
                         ["one", "two", "three"])
        self.assertEqual([m["seq"] for m in messages], [1, 2, 3])

    def test_messages_survive_a_new_store_instance(self):
        chat = self.store.create_chat()
        self.store.add_message(chat["id"], "user", "persisted")
        reopened = ChatStore(self.catalogue)
        messages = reopened.list_messages(chat["id"])
        self.assertEqual(len(messages), 1)
        self.assertEqual(messages[0]["content"], "persisted")

    def test_tool_calls_round_trip(self):
        chat = self.store.create_chat()
        calls = [{"id": "c1", "type": "function",
                  "function": {"name": "run_command",
                               "arguments": "{\"command\": \"ls\"}"}}]
        self.store.add_message(chat["id"], "assistant", "", tool_calls=calls)
        messages = self.store.list_messages(chat["id"])
        self.assertEqual(messages[0]["tool_calls"], calls)

    def test_tool_message_round_trip(self):
        chat = self.store.create_chat()
        self.store.add_message(chat["id"], "tool", "output", tool_call_id="c1")
        messages = self.store.list_messages(chat["id"])
        self.assertEqual(messages[0]["tool_call_id"], "c1")

    def test_invalid_role_raises(self):
        chat = self.store.create_chat()
        with self.assertRaises(ValueError):
            self.store.add_message(chat["id"], "wizard", "poof")

    def test_add_message_to_unknown_chat_raises(self):
        with self.assertRaises(ChatNotFoundError):
            self.store.add_message("nope", "user", "hi")

    def test_clear_messages_keeps_chat(self):
        chat = self.store.create_chat("Keep")
        self.store.add_message(chat["id"], "user", "hi")
        self.store.clear_messages(chat["id"])
        self.assertEqual(self.store.list_messages(chat["id"]), [])
        self.assertEqual(self.store.get_chat(chat["id"])["title"], "Keep")

    def test_message_database_is_sqlite(self):
        chat = self.store.create_chat()
        path = chat_db_path(chat["id"], self.store.directory)
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(16), b"SQLite format 3\x00")


if __name__ == "__main__":
    unittest.main()