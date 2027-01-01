#!/usr/bin/env python3
"""Unit tests for the chat do-later endpoints in ralphman/server.py.

Covers ``POST /api/chats/<id>/do-later``, ``POST .../undolater``,
``GET /api/chats/do-later`` (paging, title filter, invalid params,
lean rows) and the send-time promotion of a do-later chat (the
archived-chat send promotion is covered by
``test_chat_endpoints_archive``). Shared fixtures live in
``chat_endpoints_helpers.py``.

Run with:  python -m unittest ralphman.tests.chat_engine.test_chat_endpoints_do_later -v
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


class ChatDoLaterEndpointsTest(ChatEndpointsTest):

    def _chats_queue(self):
        """Subscribe to the global ``chats`` channel for this test."""
        return subscribe_with_queue(chat_api.CHATS_CHANNEL, self.addCleanup)

    def _create_chat(self, title="T"):
        status, body = _request(self.base + "/api/chats", "POST",
                                {"title": title})
        self.assertEqual(status, 201)
        return body["id"]

    def _do_later(self, chat_id):
        return _request(
            self.base + "/api/chats/%s/do-later" % chat_id, "POST", {})

    def _undolater(self, chat_id):
        return _request(
            self.base + "/api/chats/%s/undolater" % chat_id, "POST", {})

    def test_do_later_endpoint_flips_state_and_publishes(self):
        chat_id = self._create_chat()
        queue_ = self._chats_queue()
        status, body = self._do_later(chat_id)
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "do_later")
        # The state change is durable: get_chat carries the status and
        # the live list drops the chat.
        status, body = _request(self.base + "/api/chats/" + chat_id)
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "do_later")
        status, body = _request(self.base + "/api/chats")
        self.assertEqual(body["chats"], [])
        # The event rides the global ``chats`` channel with a
        # ``chat_deleted``-shaped payload (just the chat id).
        events = collect_events_until(queue_, expected=1)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["type"], "chat_do_later")
        self.assertEqual(events[0]["payload"], {"chatId": chat_id})

    def test_undolater_endpoint_flips_state_and_publishes(self):
        chat_id = self._create_chat("Restore me")
        self._do_later(chat_id)
        queue_ = self._chats_queue()
        status, body = self._undolater(chat_id)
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
        self.assertEqual(events[0]["type"], "chat_undolater")
        self.assertEqual(events[0]["payload"]["chatId"], chat_id)
        self.assertEqual(events[0]["payload"]["title"], "Restore me")
        self.assertEqual(events[0]["payload"]["position"],
                         body["chats"][0]["position"])
        self.assertEqual(sorted(events[0]["payload"]),
                         ["chatId", "position", "title"])

    def test_unknown_chat_do_later_and_undolater_are_404(self):
        for suffix in ("do-later", "undolater"):
            status, body = _request(
                self.base + "/api/chats/nope/" + suffix, "POST", {})
            self.assertEqual(status, 404, suffix)
            self.assertIn("error", body)

    def test_do_later_status_is_reachable_from_the_other_statuses(self):
        """A chat moves freely between live, do_later and archived."""
        chat_id = self._create_chat()
        status, body = self._do_later(chat_id)
        self.assertEqual(body["status"], "do_later")
        # The store-level status API is the validator; the endpoint
        # accepts only its own two transitions, so an out-of-enum
        # status can only arrive through the store (already covered at
        # store level). Here the cross-status flow itself is pinned:
        # archive from do_later, then back to live via undolater.
        status, body = _request(
            self.base + "/api/chats/%s/archive" % chat_id, "POST", {})
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "archived")
        status, body = self._undolater(chat_id)
        self.assertEqual(body["status"], "live")

    def test_do_later_list_pages_by_limit_and_offset(self):
        ids = [self._create_chat("Chat %d" % i) for i in range(4)]
        for chat_id in ids:
            self._do_later(chat_id)
        status, body = _request(self.base + "/api/chats/do-later")
        self.assertEqual(status, 200)
        # Defaults: limit 50, offset 0; every row do_later.
        self.assertEqual(body["limit"], 50)
        self.assertEqual(body["offset"], 0)
        self.assertEqual(len(body["chats"]), 4)
        # The order is most-recently-updated first; the do-later calls
        # above made that the reverse creation order. Page 1 is the
        # two most recently moved.
        status, body = _request(
            self.base + "/api/chats/do-later?limit=2&offset=0")
        self.assertEqual([c["id"] for c in body["chats"]],
                         list(reversed(ids))[:2])
        self.assertEqual(body["limit"], 2)
        status, body = _request(
            self.base + "/api/chats/do-later?limit=2&offset=2")
        self.assertEqual(len(body["chats"]), 2)
        self.assertEqual(body["offset"], 2)
        # A limit beyond the cap is clamped, echoed clamped.
        status, body = _request(
            self.base + "/api/chats/do-later?limit=999")
        self.assertEqual(body["limit"], 200)

    def test_do_later_list_title_filter(self):
        keep = self._create_chat("Alpha report")
        drop = self._create_chat("Beta notes")
        self._do_later(keep)
        self._do_later(drop)
        status, body = _request(
            self.base + "/api/chats/do-later?title=alpha")
        self.assertEqual(status, 200)
        self.assertEqual([c["id"] for c in body["chats"]], [keep])

    def test_do_later_list_invalid_params_are_400(self):
        for query in ("limit=abc", "limit=-1", "offset=abc", "offset=-3"):
            status, body = _request(
                self.base + "/api/chats/do-later?" + query)
            self.assertEqual(status, 400, query)
            self.assertIn("error", body)

    def test_do_later_list_is_not_shadowed_by_chat_id_branch(self):
        # Without a dedicated branch, "do-later" would parse as a chat
        # id and 404. The dedicated route must answer 200 instead.
        status, body = _request(self.base + "/api/chats/do-later")
        self.assertEqual(status, 200)
        self.assertIn("chats", body)

    def test_do_later_rows_stay_lean(self):
        chat_id = self._create_chat()
        self._do_later(chat_id)
        status, body = _request(self.base + "/api/chats/do-later")
        row = body["chats"][0]
        self.assertEqual(row["id"], chat_id)
        # No queuedCount: do-later chats cannot queue.
        self.assertNotIn("queuedCount", row)

    def test_send_to_do_later_chat_promotes_and_publishes(self):
        self._fake_turn("pong")
        chat_id = self._create_chat()
        self._do_later(chat_id)
        queue_ = self._chats_queue()
        status, body = _request(
            self.base + "/api/chats/%s/messages" % chat_id,
            "POST", {"text": "ping"})
        self.assertEqual(status, 202)
        self.assertTrue(self._wait_turn(chat_id))
        # The send promoted the chat: the status is live again and
        # the chat is back in the live list.
        status, body = _request(self.base + "/api/chats/" + chat_id)
        self.assertEqual(body["status"], "live")
        status, body = _request(self.base + "/api/chats")
        self.assertEqual([c["id"] for c in body["chats"]], [chat_id])
        # The send rides the same undo_later_chat publish: the payload
        # carries the restored row's trio.
        events = collect_events_until(queue_, expected=1)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["type"], "chat_undolater")
        self.assertEqual(events[0]["payload"], {
            "chatId": chat_id,
            "title": body["chats"][0]["title"],
            "position": body["chats"][0]["position"],
        })

    def test_send_to_live_chat_publishes_no_status_event(self):
        self._fake_turn("pong")
        chat_id = self._create_chat()
        queue_ = self._chats_queue()
        status, _ = _request(
            self.base + "/api/chats/%s/messages" % chat_id,
            "POST", {"text": "ping"})
        self.assertEqual(status, 202)
        self.assertTrue(self._wait_turn(chat_id))
        types = [e["type"] for e in collect_events_until(queue_)]
        for event_type in ("chat_undolater", "chat_do_later",
                           "chat_unarchived", "chat_archived"):
            self.assertNotIn(event_type, types)


if __name__ == "__main__":
    unittest.main()
