#!/usr/bin/env python3
"""Unit tests for the chat catalogue endpoints in ralphman/server.py.

Covers listing, creating, fetching (messages, turn flag, context usage,
compaction markers) and deleting chats via ``/api/chats``.

Split out of the former ``test_chat_endpoints.py``; shared fixtures live
in ``chat_endpoints_helpers.py``.

Run with:  python -m unittest ralphman.tests.chat_engine.test_chat_endpoints_catalogue -v
"""

import os
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# Importing the helper first sets up sys.path for the ralphman modules.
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


from chat_endpoints_helpers import ChatEndpointsTest, _request, paths  # noqa: F401
import ralphman.chat_api  # noqa: E402,F401
chat_api = ralphman.chat_api  # noqa: F811
import ralphman.chat_engine  # noqa: E402,F401
chat_engine = ralphman.chat_engine  # noqa: F811


class ChatCatalogueEndpointsTest(ChatEndpointsTest):

    def test_list_chats_starts_empty(self):
        status, body = _request(self.base + "/api/chats")
        self.assertEqual(status, 200)
        self.assertEqual(body["chats"], [])

    def test_list_chats_payload_carries_queued_count(self):
        # Every list record carries ``queuedCount``: 0 while the queue
        # is empty, the row count after enqueues. The queued text
        # itself stays out of the list payload.
        status, body = _request(self.base + "/api/chats", "POST",
                                {"title": "T"})
        chat_id = body["id"]
        status, body = _request(self.base + "/api/chats")
        self.assertEqual(status, 200)
        self.assertEqual(body["chats"][0]["queuedCount"], 0)
        paths.chat_store.enqueue(chat_id, "waiting one")
        paths.chat_store.enqueue(chat_id, "waiting two")
        status, body = _request(self.base + "/api/chats")
        self.assertEqual(body["chats"][0]["queuedCount"], 2)
        self.assertNotIn("waiting one", body["chats"][0])

    def test_create_chat_appears_in_list(self):
        status, body = _request(self.base + "/api/chats", "POST",
                                {"title": "First"})
        self.assertEqual(status, 201)
        chat_id = body["id"]
        status, body = _request(self.base + "/api/chats")
        self.assertEqual(status, 200)
        self.assertEqual(len(body["chats"]), 1)
        self.assertEqual(body["chats"][0]["id"], chat_id)
        self.assertEqual(body["chats"][0]["title"], "First")

    def test_get_chat_returns_messages_oldest_first(self):
        _, created = _request(self.base + "/api/chats", "POST",
                              {"title": "T"})
        chat_id = created["id"]
        paths.chat_store.add_message(chat_id, "user", "old")
        paths.chat_store.add_message(chat_id, "assistant", "new")
        status, body = _request(self.base + "/api/chats/" + chat_id)
        self.assertEqual(status, 200)
        self.assertEqual([m["content"] for m in body["messages"]],
                         ["old", "new"])

    def test_get_chat_includes_turn_running_flag(self):
        _, created = _request(self.base + "/api/chats", "POST",
                              {"title": "T"})
        chat_id = created["id"]
        # No turn running: the flag is false.
        status, body = _request(self.base + "/api/chats/" + chat_id)
        self.assertEqual(status, 200)
        self.assertIs(body["turnRunning"], False)
        # A turn running for the chat: the flag is true.
        release = threading.Event()  # noqa: F841 - kept for readability; gates the slow turn below

        def slow_turn(*, store, chat_id, user_text, should_cancel=None, **kwargs):
            store.add_message(chat_id, "user", user_text)
            while should_cancel is None or not should_cancel():
                time.sleep(0.02)
            raise chat_engine.TurnCancelled("cancelled")
        chat_api.chat_engine.run_chat_turn = slow_turn
        status, _ = _request(self.base + "/api/chats/%s/messages" % chat_id,
                             "POST", {"text": "ping"})
        self.assertEqual(status, 202)
        deadline = time.time() + 5
        while time.time() < deadline:
            status, body = _request(self.base + "/api/chats/" + chat_id)
            if body.get("turnRunning"):
                break
            time.sleep(0.02)
        self.assertIs(body["turnRunning"], True)
        _request(self.base + "/api/chats/%s/stop" % chat_id, "POST", {})
        self.assertTrue(self._wait_turn(chat_id))
        status, body = _request(self.base + "/api/chats/" + chat_id)
        self.assertIs(body["turnRunning"], False)

    def test_get_chat_includes_latest_context_usage(self):
        # The chat record carries the latest stored usage plus
        # the configured context window, so the UI's context meter is
        # correct after a refresh or an SSE reconnect.
        _, created = _request(self.base + "/api/chats", "POST",
                              {"title": "T"})
        chat_id = created["id"]
        # No messages yet: no usage key at all (the meter hides).
        status, body = _request(self.base + "/api/chats/" + chat_id)
        self.assertEqual(status, 200)
        self.assertNotIn("contextUsage", body)
        # An assistant message without usage does not produce one either.
        paths.chat_store.add_message(chat_id, "user", "hi")
        paths.chat_store.add_message(chat_id, "assistant", "hello")
        status, body = _request(self.base + "/api/chats/" + chat_id)
        self.assertNotIn("contextUsage", body)
        # The latest assistant message with usage wins, paired with the
        # configured window (default 128000) and the same percent
        # rounding the live context_usage event uses.
        paths.chat_store.add_message(
            chat_id, "assistant", "older",
            usage={"prompt_tokens": 1000, "completion_tokens": 10,
                   "total_tokens": 1010})
        paths.chat_store.add_message(
            chat_id, "assistant", "newer",
            usage={"prompt_tokens": 42000, "completion_tokens": 300,
                   "total_tokens": 42300})
        status, body = _request(self.base + "/api/chats/" + chat_id)
        self.assertEqual(status, 200)
        self.assertEqual(body["contextUsage"], {
            "promptTokens": 42000,
            "completionTokens": 300,
            "contextWindow": 128000,
            "percent": 33,
        })

    def test_get_chat_marks_compacted_tool_messages(self):
        # Tool results whose tool_call_id was compacted carry
        # a ``compacted`` flag so the UI can render a marker; the
        # stored transcript stays whole and unflagged messages are
        # untouched.
        _, created = _request(self.base + "/api/chats", "POST",
                              {"title": "T"})
        chat_id = created["id"]
        paths.chat_store.add_message(chat_id, "user", "do the thing")
        paths.chat_store.add_message(
            chat_id, "tool", "result one", tool_call_id="call_1")
        paths.chat_store.add_message(
            chat_id, "tool", "result two", tool_call_id="call_2")
        paths.chat_store.record_compaction(
            chat_id, ["call_1"], "ran the thing")
        status, body = _request(self.base + "/api/chats/" + chat_id)
        self.assertEqual(status, 200)
        flags = {m["tool_call_id"]: m.get("compacted", False)
                 for m in body["messages"] if m["role"] == "tool"}
        self.assertEqual(flags, {"call_1": True, "call_2": False})
        # The stored messages are unchanged: no flag was persisted.
        stored = paths.chat_store.list_messages(chat_id)
        self.assertNotIn("compacted", stored[1])

    def test_get_chat_marks_compacted_user_image_messages(self):
        # The image strip rule: when a compaction exists, every user
        # message with attachments except the newest one loses its
        # images in the API view and carries the ``compacted`` flag so
        # the UI can render the marker. The rule runs even when the
        # compaction recorded zero tool ids; the stored transcript
        # stays whole and unflagged.
        _, created = _request(self.base + "/api/chats", "POST",
                              {"title": "T"})
        chat_id = created["id"]
        attachment = {"name": "a.png", "mime": "image/png",
                      "data": "aaaa"}
        paths.chat_store.add_message(chat_id, "user", "first look",
                                     attachments=[attachment])
        paths.chat_store.add_message(chat_id, "user", "second look",
                                     attachments=[attachment])
        paths.chat_store.record_compaction(chat_id, [], "no tool results")
        status, body = _request(self.base + "/api/chats/" + chat_id)
        self.assertEqual(status, 200)
        flags = {m["seq"]: m.get("compacted", False)
                 for m in body["messages"] if m["role"] == "user"}
        self.assertEqual(flags, {1: True, 2: False})
        # The stored messages are unchanged: no flag was persisted and
        # the attachments are intact.
        stored = paths.chat_store.list_messages(chat_id)
        self.assertNotIn("compacted", stored[0])
        self.assertEqual(stored[0]["attachments"], [attachment])

    def _set_compact_mode(self, mode):
        """Write ``compactMode`` into this test's settings file."""
        settings = paths.get_settings_store().load()
        settings["compactMode"] = mode
        paths.get_settings_store().save(settings)

    def test_get_chat_marks_compacted_assistant_tool_call_messages(self):
        # Strip mode: an assistant message whose tool_calls entries were
        # ALL edited out of the API view carries the ``compacted`` flag
        # (the bubble renders the marker instead of vanishing), even
        # when its content survives; an assistant whose calls survive is
        # untouched.
        _, created = _request(self.base + "/api/chats", "POST",
                              {"title": "T"})
        chat_id = created["id"]
        paths.chat_store.add_message(chat_id, "user", "do the thing")
        paths.chat_store.add_message(
            chat_id, "assistant", "",
            tool_calls=[{"id": "call_1", "type": "function",
                         "function": {"name": "read_file",
                                      "arguments": '{"path": "a.txt"}'}}])
        paths.chat_store.add_message(chat_id, "tool", "result one",
                                     tool_call_id="call_1")
        paths.chat_store.add_message(
            chat_id, "assistant", "surviving content",
            tool_calls=[{"id": "call_2", "type": "function",
                         "function": {"name": "read_file",
                                      "arguments": '{"path": "b.txt"}'}}])
        paths.chat_store.record_compaction(chat_id, ["call_1"], "summary")
        status, body = _request(self.base + "/api/chats/" + chat_id)
        self.assertEqual(status, 200)
        self.assertEqual(body["compactMode"], "strip")
        flags = {m["seq"]: m.get("compacted", False)
                 for m in body["messages"]}
        # seq 2 (empty content, every call dropped) and seq 3 (the
        # stripped tool row) are flagged; seq 1 (plain user) and seq 4
        # (call_2 survives the strip) are not.
        self.assertEqual(flags, {1: False, 2: True, 3: True, 4: False})
        # The stored transcript stays whole.
        stored = paths.chat_store.list_messages(chat_id)
        self.assertNotIn("compacted", stored[1])

    def test_get_chat_placeholder_mode_flags_tool_rows_not_assistants(self):
        # Placeholder mode: the tool row is placeholdered (flagged) but
        # the assistant's tool_calls entries survive intact in the view,
        # so its bubble is NOT marked.
        self._set_compact_mode("placeholder")
        _, created = _request(self.base + "/api/chats", "POST",
                              {"title": "T"})
        chat_id = created["id"]
        paths.chat_store.add_message(chat_id, "user", "do the thing")
        paths.chat_store.add_message(
            chat_id, "assistant", "",
            tool_calls=[{"id": "call_1", "type": "function",
                         "function": {"name": "read_file",
                                      "arguments": '{"path": "a.txt"}'}}])
        paths.chat_store.add_message(chat_id, "tool", "result one",
                                     tool_call_id="call_1")
        paths.chat_store.record_compaction(chat_id, ["call_1"], "summary")
        status, body = _request(self.base + "/api/chats/" + chat_id)
        self.assertEqual(status, 200)
        self.assertEqual(body["compactMode"], "placeholder")
        flags = {m["seq"]: m.get("compacted", False)
                 for m in body["messages"]}
        self.assertEqual(flags, {1: False, 2: False, 3: True})

    def test_get_chat_truncate_mode_flags_every_pre_cutoff_message(self):
        # Truncate mode: the cutoff is the assistant carrying the latest
        # compact call; every message before it (user, assistant, tool,
        # images included) carries the flag, the cutoff message and
        # everything after it do not.
        self._set_compact_mode("truncate")
        _, created = _request(self.base + "/api/chats", "POST",
                              {"title": "T"})
        chat_id = created["id"]
        attachment = {"name": "a.png", "mime": "image/png",
                      "data": "aaaa"}
        paths.chat_store.add_message(chat_id, "user", "old stuff",
                                     attachments=[attachment])
        paths.chat_store.add_message(
            chat_id, "assistant", "",
            tool_calls=[{"id": "compactc1", "type": "function",
                         "function": {"name": "compact",
                                      "arguments": '{"summary": "s"}'}}])
        paths.chat_store.add_message(chat_id, "tool", "ok",
                                     tool_call_id="compactc1")
        paths.chat_store.add_message(chat_id, "user", "new stuff")
        paths.chat_store.add_message(chat_id, "assistant", "done")
        paths.chat_store.record_compaction(chat_id, [], "s")
        status, body = _request(self.base + "/api/chats/" + chat_id)
        self.assertEqual(status, 200)
        self.assertEqual(body["compactMode"], "truncate")
        flags = {m["seq"]: m.get("compacted", False)
                 for m in body["messages"]}
        # Cutoff = seq 2 (the compact call's assistant): only seq 1 is
        # flagged; the cutoff message and everything after survive.
        self.assertEqual(flags, {1: True, 2: False, 3: False, 4: False,
                                 5: False})

    def test_get_unknown_chat_is_404(self):
        status, body = _request(self.base + "/api/chats/nope")
        self.assertEqual(status, 404)
        self.assertIn("error", body)

    def test_delete_chat_removes_it(self):
        _, created = _request(self.base + "/api/chats", "POST",
                              {"title": "T"})
        chat_id = created["id"]
        status, body = _request(self.base + "/api/chats/" + chat_id, "DELETE")
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        status, _ = _request(self.base + "/api/chats/" + chat_id)
        self.assertEqual(status, 404)

    def test_delete_chat_with_open_connection_removes_file(self):
        """Deleting a chat whose database is open must still succeed.

        The store caches connections; delete must close them first so the
        file is not locked (which fails on Windows).
        """
        _, created = _request(self.base + "/api/chats", "POST",
                              {"title": "T"})
        chat_id = created["id"]
        # Open (and cache) a connection by reading the chat's messages.
        paths.chat_store.list_messages(chat_id)
        status, body = _request(self.base + "/api/chats/" + chat_id, "DELETE")
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        path = os.path.join(self.tmpdir, "chats", "chat-%s.db" % chat_id)
        self.assertFalse(os.path.exists(path))

    def test_delete_unknown_chat_is_404(self):
        status, _ = _request(self.base + "/api/chats/nope", "DELETE")
        self.assertEqual(status, 404)


if __name__ == "__main__":
    unittest.main()
