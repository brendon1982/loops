#!/usr/bin/env python3
"""Unit tests for the chat archive endpoints in ralphman/server.py.

Covers ``POST /api/chats/<id>/archive``, ``POST .../unarchive``,
``GET /api/chats/archived`` (paging, title filter, invalid params) and
the send-time unarchive of an archived chat. Shared fixtures live in
``chat_endpoints_helpers.py``.

Run with:  python -m unittest ralphman.tests.chat_engine.test_chat_endpoints_archive -v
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

from chat_endpoints_helpers import ChatEndpointsTest, _request  # noqa: F401
import ralphman.chat_api  # noqa: E402,F401
chat_api = ralphman.chat_api  # noqa: F811
from event_wait_helpers import collect_events_until, subscribe_with_queue  # noqa: E402


class ChatArchiveEndpointsTest(ChatEndpointsTest):

    def _chats_queue(self):
        """Subscribe to the global ``chats`` channel for this test."""
        return subscribe_with_queue(chat_api.CHATS_CHANNEL, self.addCleanup)

    def _create_chat(self, title="T"):
        status, body = _request(self.base + "/api/chats", "POST",
                                {"title": title})
        self.assertEqual(status, 201)
        return body["id"]

    def test_archive_endpoint_flips_state_and_publishes(self):
        chat_id = self._create_chat()
        queue_ = self._chats_queue()
        status, body = _request(
            self.base + "/api/chats/%s/archive" % chat_id, "POST", {})
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "archived")
        # The state change is durable: get_chat carries the status and
        # the live list drops the chat.
        status, body = _request(self.base + "/api/chats/" + chat_id)
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "archived")
        status, body = _request(self.base + "/api/chats")
        self.assertEqual(body["chats"], [])
        # The event rides the global ``chats`` channel with a
        # ``chat_deleted``-shaped payload (just the chat id).
        events = collect_events_until(queue_, expected=1)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["type"], "chat_archived")
        self.assertEqual(events[0]["payload"], {"chatId": chat_id})

    def test_unarchive_endpoint_flips_state_and_publishes(self):
        chat_id = self._create_chat("Restore me")
        _request(self.base + "/api/chats/%s/archive" % chat_id, "POST", {})
        queue_ = self._chats_queue()
        status, body = _request(
            self.base + "/api/chats/%s/unarchive" % chat_id, "POST", {})
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "live")
        # The chat is back in the live list.
        status, body = _request(self.base + "/api/chats")
        self.assertEqual([c["id"] for c in body["chats"]], [chat_id])
        # The event carries the restored row's trio (the chat_created
        # shape) so every tab inserts it into its live list in place —
        # the title/position are the chat's actual values.
        events = collect_events_until(queue_, expected=1)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["type"], "chat_unarchived")
        self.assertEqual(events[0]["payload"]["chatId"], chat_id)
        self.assertEqual(events[0]["payload"]["title"], "Restore me")
        self.assertEqual(events[0]["payload"]["position"],
                         body["chats"][0]["position"])
        self.assertEqual(sorted(events[0]["payload"]),
                         ["chatId", "position", "title"])

    def test_unknown_chat_archive_and_unarchive_are_404(self):
        for suffix in ("archive", "unarchive"):
            status, body = _request(
                self.base + "/api/chats/nope/" + suffix, "POST", {})
            self.assertEqual(status, 404, suffix)
            self.assertIn("error", body)

    def test_archived_list_pages_by_limit_and_offset(self):
        ids = [self._create_chat("Chat %d" % i) for i in range(4)]
        for chat_id in ids:
            _request(self.base + "/api/chats/%s/archive" % chat_id,
                     "POST", {})
        status, body = _request(self.base + "/api/chats/archived")
        self.assertEqual(status, 200)
        # Defaults: limit 50, offset 0; every row archived.
        self.assertEqual(body["limit"], 50)
        self.assertEqual(body["offset"], 0)
        self.assertEqual(len(body["chats"]), 4)
        # The order is most-recently-updated first; the archive calls
        # above made that the reverse creation order. Page 1 is the
        # two most recently archived.
        status, body = _request(
            self.base + "/api/chats/archived?limit=2&offset=0")
        self.assertEqual([c["id"] for c in body["chats"]],
                         list(reversed(ids))[:2])
        self.assertEqual(body["limit"], 2)
        status, body = _request(
            self.base + "/api/chats/archived?limit=2&offset=2")
        self.assertEqual(len(body["chats"]), 2)
        self.assertEqual(body["offset"], 2)
        # A limit beyond the cap is clamped, echoed clamped.
        status, body = _request(self.base + "/api/chats/archived?limit=999")
        self.assertEqual(body["limit"], 200)

    def test_archived_list_title_filter(self):
        keep = self._create_chat("Alpha report")
        drop = self._create_chat("Beta notes")
        _request(self.base + "/api/chats/%s/archive" % keep, "POST", {})
        _request(self.base + "/api/chats/%s/archive" % drop, "POST", {})
        status, body = _request(
            self.base + "/api/chats/archived?title=alpha")
        self.assertEqual(status, 200)
        self.assertEqual([c["id"] for c in body["chats"]], [keep])

    def test_archived_list_invalid_params_are_400(self):
        for query in ("limit=abc", "limit=-1", "offset=abc", "offset=-3"):
            status, body = _request(
                self.base + "/api/chats/archived?" + query)
            self.assertEqual(status, 400, query)
            self.assertIn("error", body)

    def test_archived_list_is_not_shadowed_by_chat_id_branch(self):
        # Without a dedicated branch, "archived" would parse as a chat
        # id and 404. The dedicated route must answer 200 instead.
        status, body = _request(self.base + "/api/chats/archived")
        self.assertEqual(status, 200)
        self.assertIn("chats", body)

    def test_archived_rows_stay_lean(self):
        chat_id = self._create_chat()
        _request(self.base + "/api/chats/%s/archive" % chat_id, "POST", {})
        status, body = _request(self.base + "/api/chats/archived")
        row = body["chats"][0]
        self.assertEqual(row["id"], chat_id)
        # No queuedCount: archived chats cannot queue.
        self.assertNotIn("queuedCount", row)

    def test_send_to_archived_chat_unarchives_and_publishes(self):
        self._fake_turn("pong")
        chat_id = self._create_chat()
        _request(self.base + "/api/chats/%s/archive" % chat_id, "POST", {})
        queue_ = self._chats_queue()
        status, body = _request(
            self.base + "/api/chats/%s/messages" % chat_id,
            "POST", {"text": "ping"})
        self.assertEqual(status, 202)
        self.assertTrue(self._wait_turn(chat_id))
        # The send unarchived the chat: the status is live again and
        # the chat is back in the live list.
        status, body = _request(self.base + "/api/chats/" + chat_id)
        self.assertEqual(body["status"], "live")
        status, body = _request(self.base + "/api/chats")
        self.assertEqual([c["id"] for c in body["chats"]], [chat_id])
        # The send rides the same unarchive_chat publish: the payload
        # carries the restored row's trio.
        events = collect_events_until(queue_, expected=1)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["type"], "chat_unarchived")
        self.assertEqual(events[0]["payload"], {
            "chatId": chat_id,
            "title": body["chats"][0]["title"],
            "position": body["chats"][0]["position"],
        })

    def test_send_to_live_chat_publishes_no_archive_event(self):
        self._fake_turn("pong")
        chat_id = self._create_chat()
        queue_ = self._chats_queue()
        status, _ = _request(
            self.base + "/api/chats/%s/messages" % chat_id,
            "POST", {"text": "ping"})
        self.assertEqual(status, 202)
        self.assertTrue(self._wait_turn(chat_id))
        types = [e["type"] for e in collect_events_until(queue_)]
        self.assertNotIn("chat_unarchived", types)
        self.assertNotIn("chat_archived", types)


if __name__ == "__main__":
    unittest.main()
