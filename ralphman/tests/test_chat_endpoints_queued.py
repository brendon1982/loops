#!/usr/bin/env python3
"""Route-level tests for the per-chat queued-message endpoints.

Covers send-while-busy enqueueing and the queue management routes
``GET /api/chats/<id>/queued`` and
``DELETE /api/chats/<id>/queued/<message_id>`` via
``/api/chats/<id>/messages``.

Shared fixtures live in ``chat_endpoints_helpers.py`` (same pattern as
``test_chat_endpoints_messages.py``).

Run with:  python -m unittest ralphman.tests.test_chat_endpoints_queued -v
"""

import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# Importing the helper first sets up sys.path for the ralphman modules.
# Per-module guards (network + chat-store flush), installed below.
from shared import chat_store_guard, network_guard  # noqa: E402


def setUpModule():
    """Install both per-module guards (network + chat-store flush)."""
    network_guard.setUpModule()
    chat_store_guard.setUpModule()


def tearDownModule():
    """Uninstall both per-module guards; the store guard reports leaks."""
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()


from chat_endpoints_helpers import (  # noqa: E402
    ChatEndpointsTest, _request, stop_and_settle)
import chat_api  # noqa: E402
import chat_engine  # noqa: E402
import paths  # noqa: E402
from chats.queued import QUEUE_DEPTH_CAP  # noqa: E402


class ChatQueuedEndpointsTest(ChatEndpointsTest):

    def _start_slow_turn(self, chat_id):
        """Swap in a turn that blocks until cancelled by the stop route."""
        def slow_turn(*, store, chat_id, user_text, should_cancel=None,
                      **kwargs):
            store.add_message(chat_id, "user", user_text)
            while should_cancel is None or not should_cancel():
                time.sleep(0.02)
            raise chat_engine.TurnCancelled("cancelled")
        chat_api.chat_engine.run_chat_turn = slow_turn

    def _create_chat(self):
        _, created = _request(self.base + "/api/chats", "POST",
                              {"title": "T"})
        return created["id"]

    def test_send_while_busy_enqueues_not_in_messages(self):
        _, created = _request(self.base + "/api/chats", "POST",
                              {"title": "T"})
        chat_id = created["id"]
        self._start_slow_turn(chat_id)
        status, _ = _request(self.base + "/api/chats/%s/messages" % chat_id,
                             "POST", {"text": "first"})
        self.assertEqual(status, 202)
        # While the turn runs: 202 + queued, and NOT in the transcript.
        status, _ = _request(self.base + "/api/chats/%s/messages" % chat_id,
                             "POST", {"text": "second"})
        self.assertEqual(status, 202)
        status, body = _request(self.base + "/api/chats/" + chat_id)
        self.assertEqual([q["text"] for q in body["queued"]], ["second"])
        self.assertEqual([m["content"] for m in body["messages"]], ["first"])
        # Finish the turn so the shared teardown sees a settled state.
        # One stop is not enough once a busy send armed the queue
        # dispatcher: the drained "second" dispatches as a second
        # turn, so stop until the chat is fully settled (see
        # ``stop_and_settle`` in chat_endpoints_helpers.py).
        self.assertTrue(stop_and_settle(self.base, chat_id))

    def test_send_while_busy_with_attachments_enqueues_with_attachments(self):
        # A busy send carrying attachments enqueues like a plain busy
        # send (202, no 409) and the queued item carries the attachment
        # metadata through the queue payload.
        import base64
        _, created = _request(self.base + "/api/chats", "POST",
                              {"title": "T"})
        chat_id = created["id"]
        self._start_slow_turn(chat_id)
        status, _ = _request(self.base + "/api/chats/%s/messages" % chat_id,
                             "POST", {"text": "first"})
        self.assertEqual(status, 202)
        attachments = [{"name": "a.png", "mime": "image/png",
                        "data": base64.b64encode(b"\x89PNG").decode()}]
        status, _ = _request(self.base + "/api/chats/%s/messages" % chat_id,
                             "POST", {"text": "second",
                                      "attachments": attachments})
        self.assertEqual(status, 202)
        status, body = _request(
            self.base + "/api/chats/%s/queued" % chat_id)
        self.assertEqual([q["text"] for q in body["queued"]], ["second"])
        self.assertEqual(body["queued"][0]["attachments"], attachments)
        # getChat's ``queued`` field carries the same metadata.
        status, body = _request(self.base + "/api/chats/" + chat_id)
        self.assertEqual(body["queued"][0]["attachments"], attachments)
        # The queued dispatch turns into a second turn after the stop
        # cancels the first: settle fully (see ``stop_and_settle`` in
        # chat_endpoints_helpers.py).
        self.assertTrue(stop_and_settle(self.base, chat_id))

    def test_delete_queued_item_with_attachments(self):
        # A queued item that carries attachments deletes through the
        # same route as a text-only item (the attachments column is
        # removed with the row).
        chat_id = self._create_chat()
        store = paths.get_chat_store()
        attachments = [{"name": "a.png", "mime": "image/png",
                        "data": "aGVsbG8="}]
        record = store.enqueue(chat_id, "with image", attachments)
        self.assertEqual(record["attachments"], attachments)
        status, body = _request(
            self.base + "/api/chats/%s/queued/%d" % (chat_id, record["id"]),
            "DELETE")
        self.assertEqual(status, 200)
        self.assertEqual(body, {"ok": True})
        self.assertEqual(store.list_queued(chat_id), [])

    def test_enqueue_does_not_clear_stop_flag(self):
        # The busy/enqueue path must NOT clear the chat-level stop
        # flag: the flag clear belongs to dispatch time (later goal).
        _, created = _request(self.base + "/api/chats", "POST",
                              {"title": "T"})
        chat_id = created["id"]
        self._start_slow_turn(chat_id)
        _request(self.base + "/api/chats/%s/messages" % chat_id,
                 "POST", {"text": "first"})
        chat_api.turn_manager_module.manager.set_stop(chat_id)
        status, _ = _request(self.base + "/api/chats/%s/messages" % chat_id,
                             "POST", {"text": "second"})
        self.assertEqual(status, 202)
        self.assertTrue(
            chat_api.turn_manager_module.manager.is_stop_set(chat_id))
        # Settle fully: dispatch clears the flag and spawns the
        # queued "second" as a second turn the first stop never saw
        # (see ``stop_and_settle`` in chat_endpoints_helpers.py).
        self.assertTrue(stop_and_settle(self.base, chat_id))

    def test_send_while_idle_starts_normal_turn(self):
        self._fake_turn("pong")
        chat_id = self._create_chat()
        status, _ = _request(self.base + "/api/chats/%s/messages" % chat_id,
                             "POST", {"text": "ping"})
        self.assertEqual(status, 202)
        self.assertTrue(self._wait_turn(chat_id))
        status, body = _request(self.base + "/api/chats/" + chat_id)
        self.assertEqual([m["content"] for m in body["messages"]],
                         ["ping", "pong"])
        self.assertEqual(body["queued"], [])

    def test_list_queued_route(self):
        chat_id = self._create_chat()
        status, body = _request(
            self.base + "/api/chats/%s/queued" % chat_id)
        self.assertEqual(status, 200)
        self.assertEqual(body, {"queued": []})
        paths.get_chat_store().enqueue(chat_id, "hello")
        status, body = _request(
            self.base + "/api/chats/%s/queued" % chat_id)
        self.assertEqual(status, 200)
        self.assertEqual([q["text"] for q in body["queued"]], ["hello"])

    def test_list_queued_unknown_chat_is_404(self):
        status, body = _request(self.base + "/api/chats/nope/queued")
        self.assertEqual(status, 404)
        self.assertIn("error", body)

    def test_delete_queued_route(self):
        chat_id = self._create_chat()
        store = paths.get_chat_store()
        record = store.enqueue(chat_id, "hello")
        status, body = _request(
            self.base + "/api/chats/%s/queued/%d" % (chat_id, record["id"]),
            "DELETE")
        self.assertEqual(status, 200)
        self.assertEqual(body, {"ok": True})
        self.assertEqual(store.list_queued(chat_id), [])

    def test_delete_queued_unknown_id_is_404(self):
        chat_id = self._create_chat()
        paths.get_chat_store().enqueue(chat_id, "hello")
        status, body = _request(
            self.base + "/api/chats/%s/queued/9999" % chat_id, "DELETE")
        self.assertEqual(status, 404)
        self.assertIn("error", body)

    def test_delete_queued_unknown_chat_is_404(self):
        status, _ = _request(
            self.base + "/api/chats/nope/queued/1", "DELETE")
        self.assertEqual(status, 404)

    def test_delete_queued_non_integer_id_is_400(self):
        chat_id = self._create_chat()
        status, body = _request(
            self.base + "/api/chats/%s/queued/abc" % chat_id, "DELETE")
        self.assertEqual(status, 400)
        self.assertIn("error", body)

    def test_busy_send_rejected_when_queue_is_full(self):
        # Boundary: with a turn running, enqueues up to the cap
        # succeed (202); the next one is rejected with 429 and a
        # clear message, and the queue stays at cap rows.
        chat_id = self._create_chat()
        store = paths.get_chat_store()
        for index in range(QUEUE_DEPTH_CAP - 1):
            store.enqueue(chat_id, "pre %d" % index)
        self._start_slow_turn(chat_id)
        status, _ = _request(self.base + "/api/chats/%s/messages" % chat_id,
                             "POST", {"text": "first"})
        self.assertEqual(status, 202)
        # One enqueue fills the queue to the cap (1 + cap - 1).
        status, _ = _request(self.base + "/api/chats/%s/messages" % chat_id,
                             "POST", {"text": "last allowed"})
        self.assertEqual(status, 202)
        self.assertEqual(len(store.list_queued(chat_id)), QUEUE_DEPTH_CAP)
        # The cap-th would exceed: 429 with the server's message.
        status, body = _request(
            self.base + "/api/chats/%s/messages" % chat_id,
            "POST", {"text": "one too many"})
        self.assertEqual(status, 429)
        self.assertIn("queue is full", body["error"])
        self.assertIn(str(QUEUE_DEPTH_CAP), body["error"])
        # The rejected send stored nothing.
        self.assertEqual(len(store.list_queued(chat_id)), QUEUE_DEPTH_CAP)
        self.assertNotIn("one too many",
                         [q["text"] for q in store.list_queued(chat_id)])
        # Finish the turn so the shared teardown sees a settled state.
        # The queue is at cap and dispatches as one batch turn after
        # the stop cancels the first: settle fully (see
        # ``stop_and_settle`` in chat_endpoints_helpers.py).
        self.assertTrue(stop_and_settle(self.base, chat_id))

    def test_get_chat_payload_carries_queued(self):
        chat_id = self._create_chat()
        paths.get_chat_store().enqueue(chat_id, "waiting")
        status, body = _request(self.base + "/api/chats/" + chat_id)
        self.assertEqual(status, 200)
        self.assertEqual([q["text"] for q in body["queued"]], ["waiting"])


if __name__ == "__main__":
    unittest.main()
