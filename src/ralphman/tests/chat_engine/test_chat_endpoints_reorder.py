#!/usr/bin/env python3
"""Unit tests for the chat reordering endpoint in ralphman/server.py.

Covers ``POST /api/chats/<id>/position`` and the ``chat_reordered``
bus event.

Split out of the former ``test_chat_endpoints.py``; shared fixtures live
in ``chat_endpoints_helpers.py``.

Run with:  python -m unittest ralphman.tests.chat_engine.test_chat_endpoints_reorder -v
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


class ChatReorderEndpointsTest(ChatEndpointsTest):

    def test_reorder_chat_returns_updated_record_and_publishes(self):
        _, a = _request(self.base + "/api/chats", "POST", {"title": "A"})
        _, b = _request(self.base + "/api/chats", "POST", {"title": "B"})
        _, c = _request(self.base + "/api/chats", "POST", {"title": "C"})
        events = []
        q = chat_api.event_bus_module.bus.subscribe(chat_api.CHATS_CHANNEL)
        try:
            status, body = _request(
                self.base + "/api/chats/%s/position" % b["id"], "POST",
                {"position": 2.5})
        finally:
            while not q.empty():
                events.append(q.get_nowait())
            chat_api.event_bus_module.bus.unsubscribe(
                chat_api.CHATS_CHANNEL, q)
        self.assertEqual(status, 200)
        self.assertEqual(body["id"], b["id"])
        self.assertEqual(body["position"], 2.5)
        # The store reflects the new order: A (1.0), B (2.5), C (3.0).
        _, listed = _request(self.base + "/api/chats")
        self.assertEqual([ch["id"] for ch in listed["chats"]],
                         [a["id"], b["id"], c["id"]])
        self.assertEqual([ch["position"] for ch in listed["chats"]],
                         [1.0, 2.5, 3.0])
        # The global "chats" channel carried a chat_reordered event:
        # any tab can listen there, not just the reordered chat's own
        # channel.
        reordered = [e for e in events if e["type"] == "chat_reordered"]
        self.assertEqual(len(reordered), 1)
        self.assertEqual(reordered[0]["payload"],
                         {"chatId": b["id"], "position": 2.5})

    def test_reorder_publishes_only_on_the_global_chats_channel(self):
        # Documented decision: the per-chat publish was
        # dropped — the client listens on the global "chats" channel,
        # so the reordered chat's own channel must stay silent.
        _, created = _request(self.base + "/api/chats", "POST",
                              {"title": "T"})
        chat_events = []
        global_events = []
        chat_q = chat_api.event_bus_module.bus.subscribe(created["id"])
        global_q = chat_api.event_bus_module.bus.subscribe(
            chat_api.CHATS_CHANNEL)
        try:
            status, _ = _request(
                self.base + "/api/chats/%s/position" % created["id"],
                "POST", {"position": 9.0})
            self.assertEqual(status, 200)
            while not chat_q.empty():
                chat_events.append(chat_q.get_nowait())
            while not global_q.empty():
                global_events.append(global_q.get_nowait())
        finally:
            chat_api.event_bus_module.bus.unsubscribe(created["id"], chat_q)
            chat_api.event_bus_module.bus.unsubscribe(
                chat_api.CHATS_CHANNEL, global_q)
        self.assertEqual(chat_events, [])
        self.assertEqual([e["type"] for e in global_events],
                         ["chat_reordered"])

    def test_reorder_non_numeric_position_is_400(self):
        _, created = _request(self.base + "/api/chats", "POST",
                              {"title": "T"})
        status, body = _request(
            self.base + "/api/chats/%s/position" % created["id"], "POST",
            {"position": "left"})
        self.assertEqual(status, 400)
        self.assertIn("error", body)

    def test_reorder_missing_position_is_400(self):
        _, created = _request(self.base + "/api/chats", "POST",
                              {"title": "T"})
        status, body = _request(
            self.base + "/api/chats/%s/position" % created["id"], "POST", {})
        self.assertEqual(status, 400)
        self.assertIn("error", body)

    def test_reorder_non_live_chat_is_400_and_position_unchanged(self):
        # The UI blocks dragging a non-live chat, but the endpoint is
        # the enforcement point: reordering one is rejected and the
        # stored position is left untouched.
        _, created = _request(self.base + "/api/chats", "POST",
                              {"title": "T"})
        original = created["position"]
        _request(self.base + "/api/chats/%s/archive" % created["id"],
                 "POST", {})
        status, body = _request(
            self.base + "/api/chats/%s/position" % created["id"], "POST",
            {"position": original + 10.0})
        self.assertEqual(status, 400)
        self.assertIn("error", body)
        # The position is unchanged: get_chat carries it directly.
        record = chat_api.paths.get_chat_store().get_chat(created["id"])
        self.assertEqual(record["position"], original)

    def test_reorder_unknown_chat_is_404(self):
        status, body = _request(self.base + "/api/chats/nope/position",
                                "POST", {"position": 1.0})
        self.assertEqual(status, 404)
        self.assertIn("error", body)


if __name__ == "__main__":
    unittest.main()
