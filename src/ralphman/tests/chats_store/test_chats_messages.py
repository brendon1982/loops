#!/usr/bin/env python3
"""Message tests for the chat storage abstraction (ralphman/chats/messages.py):
add/list round-trips, ordering, tool calls, usage, and clear.

Split out of the former ``test_chats.py`` (goal: split by area).
Shared fixtures live in ``chats_helpers.py``.

Run with:  python -m unittest ralphman.tests.chats_store.test_chats_messages -v
"""

import logging
import os
import sys
import time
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
    chat_db_path,
    inspect_connect,
)


class ChatMessagesTest(ChatTemplateMixin, unittest.TestCase):
    # setUp/tearDown come from the shared template harness
    # (db_template.py): one pre-migrated catalogue per class, one copy
    # per test. ``self.catalogue`` is the copied catalogue path and
    # ``self.store`` the opened store (closed on teardown).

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
        # Same test-only journal-mode seam as the setUp store: the
        # cached catalogue connection of ``self.store`` is still open,
        # and switching it to WAL under that open connection fails with
        # "database is locked" (the seam exists precisely for this).
        reopened = ChatStore(self.catalogue,
                             journal_mode=self.template_journal_mode)
        try:
            messages = reopened.list_messages(chat["id"])
            self.assertEqual(len(messages), 1)
            self.assertEqual(messages[0]["content"], "persisted")
        finally:
            reopened.close()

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

    def test_usage_round_trips_through_add_and_list(self):
        """A usage dict written via add_message comes back as a dict."""
        chat = self.store.create_chat()
        usage = {"prompt_tokens": 100, "completion_tokens": 20,
                 "total_tokens": 120}
        self.store.add_message(chat["id"], "assistant", "hi", usage=usage)
        messages = self.store.list_messages(chat["id"])
        self.assertEqual(messages[0]["usage"], usage)
        # The stored message returned by add_message carries it too.
        stored = self.store.add_message(chat["id"], "assistant", "again",
                                        usage=usage)
        self.assertEqual(stored["usage"], usage)

    def test_message_without_usage_has_no_usage_key(self):
        """No usage written means no usage key (not an empty dict)."""
        chat = self.store.create_chat()
        self.store.add_message(chat["id"], "assistant", "hi")
        messages = self.store.list_messages(chat["id"])
        self.assertNotIn("usage", messages[0])

    def test_attachments_round_trip_through_add_and_list(self):
        """An attachment list written via add_message comes back intact."""
        chat = self.store.create_chat()
        attachments = [{"name": "diagram.png", "mime": "image/png",
                        "data": "aGVsbG8gd29ybGQ="}]
        self.store.add_message(chat["id"], "user", "look at this",
                               attachments=attachments)
        messages = self.store.list_messages(chat["id"])
        self.assertEqual(messages[0]["attachments"], attachments)
        # The stored message returned by add_message carries it too.
        stored = self.store.add_message(chat["id"], "user", "again",
                                        attachments=attachments)
        self.assertEqual(stored["attachments"], attachments)

    def test_message_without_attachments_has_no_attachments_key(self):
        """No attachments written means no attachments key (not an empty list)."""
        chat = self.store.create_chat()
        self.store.add_message(chat["id"], "user", "hi")
        messages = self.store.list_messages(chat["id"])
        self.assertNotIn("attachments", messages[0])
        # The column itself stays NULL in the database.
        path = chat_db_path(chat["id"], self.store.directory)
        conn = inspect_connect(path)
        try:
            raw = conn.execute(
                "SELECT attachments FROM messages").fetchone()[0]
        finally:
            conn.close()
        self.assertIsNone(raw)

    def test_clear_messages_removes_attachments_too(self):
        """clear_messages empties the table even with attachment rows."""
        chat = self.store.create_chat()
        self.store.add_message(
            chat["id"], "user", "see this",
            attachments=[{"name": "a.png", "mime": "image/png",
                          "data": "AAA="}])
        self.store.clear_messages(chat["id"])
        self.assertEqual(self.store.list_messages(chat["id"]), [])

    def test_delete_chat_removes_database_with_attachments(self):
        """delete_chat removes the chat database even with attachment rows."""
        chat = self.store.create_chat("Doomed")
        self.store.add_message(
            chat["id"], "user", "see this",
            attachments=[{"name": "a.png", "mime": "image/png",
                          "data": "AAA="}])
        path = chat_db_path(chat["id"], self.store.directory)
        self.store.delete_chat(chat["id"])
        self.assertFalse(os.path.isfile(path))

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

    def test_flush_timer_logs_and_survives_a_failing_flush(self):
        """A failing flush is logged and the timer keeps retrying."""
        import threading

        store = ChatStore(self.catalogue,
                          journal_mode=self.template_journal_mode,
                          flush_interval=0.01)
        original_flush = store._flush_commits
        calls = []

        def failing_flush():
            calls.append(1)
            raise RuntimeError("flush exploded")

        store._flush_commits = failing_flush
        store._pending_writes = 1
        # Capture records via a handler attached to the logger: the
        # timer thread emits from another thread, and assertLogs.output
        # is formatted text that races the thread, while the handler
        # sees the LogRecord objects directly.
        records = []

        class _Collector(logging.Handler):
            def emit(self, record):
                records.append(record)

        logger_obj = logging.getLogger("ralphman.chats.messages")
        collector = _Collector()
        logger_obj.addHandler(collector)
        timer = threading.Thread(target=store._flush_timer_loop,
                                 daemon=True)
        try:
            timer.start()
            deadline = time.time() + 5.0
            while time.time() < deadline and len(calls) < 2:
                time.sleep(0.01)
            # The retry behavior is intact: the timer ticked again after
            # the first failure instead of dying.
            self.assertGreaterEqual(len(calls), 2)
            self.assertTrue(timer.is_alive())
            # The message names the failure; the traceback (exc_info)
            # carries the "flush exploded" text.
            self.assertTrue(any("flush failed" in r.getMessage()
                                for r in records))
            self.assertTrue(any(r.exc_info is not None
                                and "flush exploded" in
                                str(r.exc_info[1]) for r in records))
        finally:
            logger_obj.removeHandler(collector)
            store._closed = True
            store._flush_commits = original_flush
            timer.join(timeout=5)
            store.close()

    def test_message_database_is_sqlite(self):
        chat = self.store.create_chat()
        path = chat_db_path(chat["id"], self.store.directory)
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(16), b"SQLite format 3\x00")


if __name__ == "__main__":
    unittest.main()
