#!/usr/bin/env python3
"""Endpoint tests for POST /api/chats/<id>/branch.

Covers the branch route and its ``chat_api.branch_chat`` helper: the
201 response record (new catalogue row + copied transcript prefix),
the ``chat_created`` catalogue event, 404 on an unknown source chat,
400 on a malformed body, and 400 on an invalid cut driven by the
store's per-cut validation (a dangling parkable call). Shared
fixtures live in ``chat_endpoints_helpers.py``.

Run with:  python -m unittest ralphman.tests.chat_engine.test_chat_endpoints_branch -v
"""

import os
import sys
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

from chat_endpoints_helpers import ChatEndpointsTest, _request  # noqa: E402
import ralphman.chat_api  # noqa: E402
chat_api = ralphman.chat_api  # noqa: F811
from event_wait_helpers import collect_events_until, subscribe_with_queue  # noqa: E402


class ChatBranchEndpointsTest(ChatEndpointsTest):

    def _chats_queue(self):
        """Subscribe to the global ``chats`` channel for this test."""
        return subscribe_with_queue(chat_api.CHATS_CHANNEL, self.addCleanup)

    def _create_chat_with_transcript(self, title="Source"):
        """Create a chat and seed it through the store directly.

        The branch cut is plain message storage — no turn machinery is
        involved — so the fixture writes the transcript via the store
        instead of faking a turn.
        """
        status, body = _request(self.base + "/api/chats", "POST",
                                {"title": title})
        self.assertEqual(status, 201)
        store = chat_api.paths.get_chat_store()
        store.add_message(body["id"], "user", "hello")          # seq 1
        store.add_message(body["id"], "assistant", "hi there")  # seq 2
        return body["id"]

    def _branch(self, chat_id, body):
        return _request(self.base + "/api/chats/%s/branch" % chat_id,
                        "POST", body)

    def test_branch_returns_201_with_new_chat_record(self):
        source_id = self._create_chat_with_transcript()
        status, body = self._branch(source_id, {"atSeq": 1})
        self.assertEqual(status, 201)
        # The catalogue row: prefixed title, live status, end of list.
        self.assertNotEqual(body["id"], source_id)
        self.assertEqual(body["title"], "Branch: Source")
        self.assertEqual(body["status"], "live")
        status, listed = _request(self.base + "/api/chats")
        self.assertEqual([c["id"] for c in listed["chats"]],
                         [source_id, body["id"]])

    def test_branch_transcript_is_the_source_prefix(self):
        source_id = self._create_chat_with_transcript()
        _, branch = self._branch(source_id, {"atSeq": 1})
        status, view = _request(
            self.base + "/api/chats/" + branch["id"])
        self.assertEqual(status, 200)
        self.assertEqual([m["seq"] for m in view["messages"]], [1])
        self.assertEqual([m["content"] for m in view["messages"]],
                         ["hello"])
        # The source is untouched.
        status, view = _request(self.base + "/api/chats/" + source_id)
        self.assertEqual([m["content"] for m in view["messages"]],
                         ["hello", "hi there"])

    def test_branch_publishes_chat_created_on_chats_channel(self):
        source_id = self._create_chat_with_transcript()
        queue_ = self._chats_queue()
        _, branch = self._branch(source_id, {"atSeq": 2})
        events = collect_events_until(queue_, expected=1)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["type"], "chat_created")
        self.assertEqual(events[0]["payload"], {
            "chatId": branch["id"],
            "title": branch["title"],
            "position": branch["position"],
        })

    def test_unknown_source_chat_is_404(self):
        status, body = self._branch("no-such-chat", {"atSeq": 1})
        self.assertEqual(status, 404)
        self.assertIn("error", body)

    def test_malformed_body_is_400(self):
        source_id = self._create_chat_with_transcript()
        for bad in ({}, {"atSeq": "1"}, {"atSeq": None},
                    {"atSeq": True}, {"atSeq": 1.5}):
            status, body = self._branch(source_id, bad)
            self.assertEqual(status, 400, bad)
            self.assertIn("error", body)

    def test_invalid_cut_is_400(self):
        # Drive the store's cut validation: a parkable call announced
        # with no result at or below the cut leaves the prefix ending
        # inside the dangling window.
        source_id = self._create_chat_with_transcript()
        store = chat_api.paths.get_chat_store()
        store.add_message(source_id, "assistant", "", tool_calls=[
            {"id": "call-w", "type": "function",
             "function": {"name": "goal_watch", "arguments": "{}"}}])
        status, body = self._branch(source_id, {"atSeq": 3})
        self.assertEqual(status, 400)
        self.assertIn("error", body)
        # The rejection leaves no branch chat behind.
        status, listed = _request(self.base + "/api/chats")
        self.assertEqual([c["id"] for c in listed["chats"]], [source_id])


if __name__ == "__main__":
    unittest.main()
