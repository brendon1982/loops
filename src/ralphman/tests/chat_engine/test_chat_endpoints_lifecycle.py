#!/usr/bin/env python3
"""Bus-event tests for the chat catalogue lifecycle endpoints.

Covers the ``chat_created`` publish on ``POST /api/chats`` and the
``chat_deleted`` publish on ``DELETE /api/chats/<id>``: both ride the
global ``chats`` channel so every tab's catalogue can patch in place
(same delivery shape as ``chat_reordered`` — see
``test_chat_endpoints_reorder.py``).

Run with:  python -m unittest ralphman.tests.chat_engine.test_chat_endpoints_lifecycle -v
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


class ChatLifecycleEventsTest(ChatEndpointsTest):

    def _drain(self, q):
        """Collect and unsubscribe a subscribed queue (test helper)."""
        events = []
        while not q.empty():
            events.append(q.get_nowait())
        return events

    def test_create_chat_publishes_chat_created_on_the_chats_channel(self):
        q = chat_api.event_bus_module.bus.subscribe(chat_api.CHATS_CHANNEL)
        try:
            status, created = _request(self.base + "/api/chats", "POST",
                                       {"title": "A"})
        finally:
            events = self._drain(q)
            chat_api.event_bus_module.bus.unsubscribe(
                chat_api.CHATS_CHANNEL, q)
        self.assertEqual(status, 201)
        created_events = [e for e in events if e["type"] == "chat_created"]
        self.assertEqual(len(created_events), 1)
        # The payload carries the full record the client needs to
        # insert the row in place: id, title and position.
        self.assertEqual(created_events[0]["payload"], {
            "chatId": created["id"],
            "title": "A",
            "position": created["position"],
        })

    def test_delete_chat_publishes_chat_deleted_on_the_chats_channel(self):
        _, created = _request(self.base + "/api/chats", "POST",
                              {"title": "A"})
        q = chat_api.event_bus_module.bus.subscribe(chat_api.CHATS_CHANNEL)
        try:
            status, body = _request(
                self.base + "/api/chats/%s" % created["id"], "DELETE")
        finally:
            events = self._drain(q)
            chat_api.event_bus_module.bus.unsubscribe(
                chat_api.CHATS_CHANNEL, q)
        self.assertEqual(status, 200)
        self.assertEqual(body, {"ok": True})
        deleted_events = [e for e in events if e["type"] == "chat_deleted"]
        self.assertEqual(len(deleted_events), 1)
        self.assertEqual(deleted_events[0]["payload"],
                         {"chatId": created["id"]})

    def test_create_chat_still_works_when_the_publish_fails(self):
        # A broken bus must never break the mutation: the chat row is
        # committed by the store first and the publish is best-effort.
        original = chat_api.event_bus_module.bus.publish

        def exploding_publish(*args, **kwargs):
            raise RuntimeError("bus is down")

        chat_api.event_bus_module.bus.publish = exploding_publish
        try:
            status, created = _request(self.base + "/api/chats", "POST",
                                       {"title": "A"})
        finally:
            chat_api.event_bus_module.bus.publish = original
        self.assertEqual(status, 201)
        _, listed = _request(self.base + "/api/chats")
        self.assertEqual([ch["id"] for ch in listed["chats"]],
                         [created["id"]])

    def test_delete_chat_still_works_when_the_publish_fails(self):
        _, created = _request(self.base + "/api/chats", "POST",
                              {"title": "A"})
        original = chat_api.event_bus_module.bus.publish

        def exploding_publish(*args, **kwargs):
            raise RuntimeError("bus is down")

        chat_api.event_bus_module.bus.publish = exploding_publish
        try:
            status, _ = _request(
                self.base + "/api/chats/%s" % created["id"], "DELETE")
        finally:
            chat_api.event_bus_module.bus.publish = original
        self.assertEqual(status, 200)
        _, listed = _request(self.base + "/api/chats")
        self.assertEqual(listed["chats"], [])

    def test_delete_unknown_chat_publishes_nothing(self):
        q = chat_api.event_bus_module.bus.subscribe(chat_api.CHATS_CHANNEL)
        try:
            status, _ = _request(self.base + "/api/chats/nope", "DELETE")
        finally:
            events = self._drain(q)
            chat_api.event_bus_module.bus.unsubscribe(
                chat_api.CHATS_CHANNEL, q)
        self.assertEqual(status, 404)
        self.assertEqual(events, [])


if __name__ == "__main__":
    unittest.main()
