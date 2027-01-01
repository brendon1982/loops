#!/usr/bin/env python3
"""Unit tests for the chat message/turn endpoints in ralphman/server.py.

Covers sending messages, stopping turns, and turn failure handling via
``/api/chats/<id>/messages`` and ``/api/chats/<id>/stop``.

Split out of the former ``test_chat_endpoints.py``; shared fixtures live
in ``chat_endpoints_helpers.py``.

Run with:  python -m unittest ralphman.tests.chat_engine.test_chat_endpoints_messages -v
"""

import base64
import os
import sys
import threading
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


from ralphman.tests.chat_endpoints_helpers import (  # noqa: F401
    ChatEndpointsTest, _request, stop_and_settle)
import ralphman.chat_api
chat_api = ralphman.chat_api  # noqa: F811
import ralphman.chat_engine
chat_engine = ralphman.chat_engine  # noqa: F811


class ChatMessageEndpointsTest(ChatEndpointsTest):

    def test_send_message_returns_202_and_turn_completes(self):
        self._fake_turn("pong")
        _, created = _request(self.base + "/api/chats", "POST",
                              {"title": "T"})
        chat_id = created["id"]
        status, body = _request(self.base + "/api/chats/%s/messages" % chat_id,
                                "POST", {"text": "ping"})
        self.assertEqual(status, 202)
        self.assertTrue(self._wait_turn(chat_id))
        turn = chat_api.turn_manager_module.manager.get_turn(chat_id)
        self.assertEqual(turn.state, "completed")
        status, body = _request(self.base + "/api/chats/" + chat_id)
        contents = [m["content"] for m in body["messages"]]
        self.assertEqual(contents, ["ping", "pong"])

    def test_record_carries_turn_mode_from_the_manager(self):
        # The getChat record's turnMode mirrors the turn manager's
        # current mode (default "thinking" with no turn running), so a
        # client opening the chat seeds the placeholder from it.
        self._fake_turn("pong")
        _, created = _request(self.base + "/api/chats", "POST",
                              {"title": "T"})
        chat_id = created["id"]
        manager = chat_api.turn_manager_module.manager
        status, body = _request(self.base + "/api/chats/" + chat_id)
        self.assertEqual(status, 200)
        self.assertFalse(body["turnRunning"])
        self.assertEqual(body["turnMode"], "thinking")
        manager.set_turn_mode(chat_id, "executing")
        status, body = _request(self.base + "/api/chats/" + chat_id)
        self.assertEqual(body["turnMode"], "thinking")
        release = threading.Event()

        def chat_fn(base_url, api_key, model, messages, **kwargs):
            release.wait(timeout=5)
            return {"content": "ok"}

        chat_api.chat_engine.run_chat_turn = (
            lambda **kw: chat_fn(None, None, None, kw["store"]
                                 .list_messages(chat_id), **kw))
        status, _ = _request(self.base + "/api/chats/%s/messages" % chat_id,
                             "POST", {"text": "ping"})
        self.assertEqual(status, 202)
        # Wait until the worker's turn object is visible to the manager.
        deadline = time.time() + 5
        while not manager.is_running(chat_id) and time.time() < deadline:
            time.sleep(0.01)
        self.assertTrue(manager.is_running(chat_id))
        try:
            manager.set_turn_mode(chat_id, "executing")
            status, body = _request(self.base + "/api/chats/" + chat_id)
            self.assertTrue(body["turnRunning"])
            self.assertEqual(body["turnMode"], "executing")
        finally:
            release.set()
            self.assertTrue(self._wait_turn(chat_id))

    def test_send_forwards_board_limit_settings_to_turn(self):
        # chat_api must read boardQueryLimit / boardSearchLimit from the
        # settings and pass them into run_chat_turn as query_limit /
        # search_limit. The result ceiling no longer has a run_chat_turn
        # kwarg: it lives in the toolPolicy block, and the whole
        # settings dict rides into the turn — the engine builds its
        # tool-policy chain from it, so the contract is that the
        # settings survive the hop intact (the engine test proves the
        # chain truncates).
        captured = {}

        def fake_turn(*, store, chat_id, user_text, **kwargs):
            captured.update(kwargs)
            store.add_message(chat_id, "user", user_text)
            store.add_message(chat_id, "assistant", "ok")
            return {"reply": "ok"}

        chat_api.chat_engine.run_chat_turn = fake_turn
        _, created = _request(self.base + "/api/chats", "POST",
                              {"title": "T"})
        chat_id = created["id"]
        status, _ = _request(self.base + "/api/chats/%s/messages" % chat_id,
                             "POST", {"text": "ping"})
        self.assertEqual(status, 202)
        self.assertTrue(self._wait_turn(chat_id))
        self.assertEqual(captured.get("query_limit"), 100)
        self.assertEqual(captured.get("search_limit"), 20)
        self.assertEqual(
            captured["settings"]["toolPolicy"]["resultCeiling"]["chars"],
            32000)
        self.assertNotIn("max_board_tool_chars", captured)
        self.assertNotIn("maxOutput", captured["settings"])
        self.assertNotIn("boardToolMaxChars", captured["settings"])

    def test_send_with_attachments_and_no_text_is_accepted(self):
        # The composer allows a send carrying attachments but no text:
        # the route must not reject the empty text field, and the stored
        # user message carries the attachments with empty content.
        def fake_turn(*, store, chat_id, user_text, user_attachments=None,
                      **kwargs):
            store.add_message(chat_id, "user", user_text,
                              attachments=user_attachments)
            store.add_message(chat_id, "assistant", "pong")
            return {"reply": "pong"}
        chat_api.chat_engine.run_chat_turn = fake_turn
        _, created = _request(self.base + "/api/chats", "POST",
                              {"title": "T"})
        chat_id = created["id"]
        attachment = {"name": "a.png", "mime": "image/png",
                      "data": base64.b64encode(b"aaaa").decode("ascii")}
        status, _ = _request(self.base + "/api/chats/%s/messages" % chat_id,
                             "POST", {"text": "",
                                      "attachments": [attachment]})
        self.assertEqual(status, 202)
        self.assertTrue(self._wait_turn(chat_id))
        status, body = _request(self.base + "/api/chats/" + chat_id)
        user = [m for m in body["messages"] if m["role"] == "user"][0]
        self.assertEqual(user["content"], "")
        self.assertEqual(user["attachments"], [attachment])

    def test_send_with_multiple_images_is_accepted_and_persisted(self):
        # Happy path: two valid image attachments pass validation and
        # are persisted on the stored user message.
        # The fake turn persists the user message with the attachments
        # the engine would have received (``user_attachments``), so the
        # stored record can be asserted.
        def fake_turn(*, store, chat_id, user_text, user_attachments=None,
                      **kwargs):
            store.add_message(chat_id, "user", user_text,
                              attachments=user_attachments)
            store.add_message(chat_id, "assistant", "pong")
            return {"reply": "pong"}
        chat_api.chat_engine.run_chat_turn = fake_turn
        _, created = _request(self.base + "/api/chats", "POST",
                              {"title": "T"})
        chat_id = created["id"]
        attachments = [
            {"name": "a.png", "mime": "image/png",
             "data": base64.b64encode(b"aaaa").decode("ascii")},
            {"name": "b.jpg", "mime": "image/jpeg",
             "data": base64.b64encode(b"bbbb").decode("ascii")},
        ]
        status, _ = _request(self.base + "/api/chats/%s/messages" % chat_id,
                             "POST", {"text": "ping",
                                      "attachments": attachments})
        self.assertEqual(status, 202)
        self.assertTrue(self._wait_turn(chat_id))
        status, body = _request(self.base + "/api/chats/" + chat_id)
        user = [m for m in body["messages"] if m["role"] == "user"][0]
        self.assertEqual(user["attachments"], attachments)

    def test_send_with_oversized_image_is_400(self):
        # The decoded payload exceeds the configured limit (10 MB by
        # default); the error names the offending image.
        _, created = _request(self.base + "/api/chats", "POST",
                              {"title": "T"})
        chat_id = created["id"]
        # 11 MB of incompressible bytes: the base64 body (~14.7 MB)
        # exceeds the route's body cap, so the route must reject it with
        # a 400 naming the configured limit rather than dropping the
        # connection or returning a generic error.
        big = base64.b64encode(os.urandom(11 * 1024 * 1024)).decode("ascii")
        status, body = _request(self.base + "/api/chats/%s/messages" % chat_id,
                                "POST",
                                {"text": "ping",
                                 "attachments": [
                                     {"name": "huge.png",
                                      "mime": "image/png", "data": big}]})
        self.assertEqual(status, 400)
        self.assertIn("too large", body["error"])
        self.assertIn("10 MB", body["error"])

    def test_send_with_oversized_but_body_fitting_image_is_400(self):
        # The decoded payload exceeds the configured limit but the
        # base64 body still fits under the route's body cap, so the
        # attachment validator rejects it and names the offending image.
        _, created = _request(self.base + "/api/chats", "POST",
                              {"title": "T"})
        chat_id = created["id"]
        # 10.5 MB of zeros: compresses to a small base64 body, but the
        # decoded size exceeds the 10 MB limit.
        big = base64.b64encode(b"\x00" * (10 * 1024 * 1024 + 512 * 1024))
        status, body = _request(self.base + "/api/chats/%s/messages" % chat_id,
                                "POST",
                                {"text": "ping",
                                 "attachments": [
                                     {"name": "big.png",
                                      "mime": "image/png",
                                      "data": big.decode("ascii")}]})
        self.assertEqual(status, 400)
        self.assertIn("big.png", body["error"])
        self.assertIn("too large", body["error"])

    def test_send_with_non_image_mime_is_400(self):
        _, created = _request(self.base + "/api/chats", "POST",
                              {"title": "T"})
        chat_id = created["id"]
        status, body = _request(self.base + "/api/chats/%s/messages" % chat_id,
                                "POST",
                                {"text": "ping",
                                 "attachments": [
                                     {"name": "doc.pdf",
                                      "mime": "application/pdf",
                                      "data": base64.b64encode(b"x")
                                      .decode("ascii")}]})
        self.assertEqual(status, 400)
        self.assertIn("doc.pdf", body["error"])
        self.assertIn("image", body["error"])

    def test_send_with_malformed_attachment_is_400(self):
        _, created = _request(self.base + "/api/chats", "POST",
                              {"title": "T"})
        chat_id = created["id"]
        cases = [
            # Not an object.
            ["not-an-object"],
            # Missing base64 data.
            [{"name": "a.png", "mime": "image/png"}],
            # Invalid base64 payload.
            [{"name": "a.png", "mime": "image/png", "data": "!!!not-base64"}],
            # Attachments is not a list.
            {"name": "a.png", "mime": "image/png", "data": "eA=="},
        ]
        for attachments in cases:
            status, body = _request(
                self.base + "/api/chats/%s/messages" % chat_id,
                "POST", {"text": "ping", "attachments": attachments})
            self.assertEqual(status, 400, attachments)
            self.assertIn("error", body)

    def test_double_send_while_turn_running_enqueues(self):
        def slow_turn(*, store, chat_id, user_text, should_cancel=None, **kwargs):
            store.add_message(chat_id, "user", user_text)
            # Block until the turn is cancelled by the stop endpoint.
            while should_cancel is None or not should_cancel():
                time.sleep(0.02)
            raise chat_engine.TurnCancelled("cancelled")
        chat_api.chat_engine.run_chat_turn = slow_turn
        _, created = _request(self.base + "/api/chats", "POST",
                              {"title": "T"})
        chat_id = created["id"]
        status, _ = _request(self.base + "/api/chats/%s/messages" % chat_id,
                             "POST", {"text": "ping"})
        self.assertEqual(status, 202)
        # A second send while the first turn runs joins the chat's
        # queue instead of spawning a second turn (text-only, not in
        # the transcript).
        status, _ = _request(self.base + "/api/chats/%s/messages" % chat_id,
                             "POST", {"text": "again"})
        self.assertEqual(status, 202)
        status, body = _request(self.base + "/api/chats/" + chat_id)
        self.assertEqual([q["text"] for q in body["queued"]], ["again"])
        self.assertNotIn("again", [m["content"] for m in body["messages"]])
        # Stop the turn, then it must finish as cancelled. One stop
        # is not enough: the queued "again" dispatches as a second
        # turn after the first one's stop-cancel, and the manager's
        # single-slot record replaces the cancelled turn with the
        # dispatched one. So capture EVERY turn's terminal state
        # through completion callbacks (fire on the worker threads,
        # one-shot each; registered directly, no dispatcher arming):
        # the first turn is the stop-cancelled one, the dispatched
        # second turn is cancelled by the settle loop's next stop -
        # so every observed state must be "cancelled" (see
        # ``stop_and_settle`` in chat_endpoints_helpers.py).
        states = []
        states_lock = threading.Lock()

        def capture_state(chat_id_, turn_):
            with states_lock:
                states.append(turn_.state)

        turn_manager = chat_api.turn_manager_module.manager
        turn_manager.on_complete(chat_id, capture_state)
        status, body = _request(self.base + "/api/chats/%s/stop" % chat_id,
                                "POST", {})
        self.assertEqual(status, 200)
        self.assertTrue(stop_and_settle(self.base, chat_id))
        with states_lock:
            observed = list(states)
        self.assertTrue(observed)
        self.assertEqual(observed, ["cancelled"] * len(observed))

    def test_stop_without_running_turn_is_409(self):
        _, created = _request(self.base + "/api/chats", "POST",
                              {"title": "T"})
        chat_id = created["id"]
        status, body = _request(self.base + "/api/chats/%s/stop" % chat_id,
                                "POST", {})
        self.assertEqual(status, 409)
        self.assertIn("error", body)

    def test_stop_unknown_chat_is_404(self):
        status, _ = _request(self.base + "/api/chats/nope/stop", "POST", {})
        self.assertEqual(status, 404)

    def test_delete_chat_with_running_turn_is_409(self):
        def slow_turn(*, store, chat_id, user_text, should_cancel=None, **kwargs):
            store.add_message(chat_id, "user", user_text)
            while should_cancel is None or not should_cancel():
                time.sleep(0.02)
            raise chat_engine.TurnCancelled("cancelled")
        chat_api.chat_engine.run_chat_turn = slow_turn
        _, created = _request(self.base + "/api/chats", "POST",
                              {"title": "T"})
        chat_id = created["id"]
        status, _ = _request(self.base + "/api/chats/%s/messages" % chat_id,
                             "POST", {"text": "ping"})
        self.assertEqual(status, 202)
        # Wait until the worker thread has actually started the turn so
        # the busy check below is deterministic (the 202 returns before
        # the thread is running).
        deadline = time.time() + 5.0
        while time.time() < deadline and not \
                chat_api.turn_manager_module.manager.is_running(chat_id):
            time.sleep(0.02)
        status, body = _request(self.base + "/api/chats/" + chat_id, "DELETE")
        self.assertEqual(status, 409)
        self.assertIn("error", body)
        _request(self.base + "/api/chats/%s/stop" % chat_id, "POST", {})
        self.assertTrue(self._wait_turn(chat_id))
        status, _ = _request(self.base + "/api/chats/" + chat_id, "DELETE")
        self.assertEqual(status, 200)

    def test_send_empty_message_is_400(self):
        _, created = _request(self.base + "/api/chats", "POST",
                              {"title": "T"})
        chat_id = created["id"]
        status, body = _request(self.base + "/api/chats/%s/messages" % chat_id,
                                "POST", {"text": "   "})
        self.assertEqual(status, 400)
        self.assertIn("error", body)

    def test_send_to_unknown_chat_is_404(self):
        self._fake_turn()
        status, _ = _request(self.base + "/api/chats/nope/messages", "POST",
                             {"text": "hi"})
        self.assertEqual(status, 404)

    def test_turn_failure_marks_turn_error(self):
        def failing_turn(**kwargs):
            raise RuntimeError("API unreachable")
        chat_api.chat_engine.run_chat_turn = failing_turn
        _, created = _request(self.base + "/api/chats", "POST",
                              {"title": "T"})
        chat_id = created["id"]
        status, _ = _request(self.base + "/api/chats/%s/messages" % chat_id,
                             "POST", {"text": "hi"})
        self.assertEqual(status, 202)
        self.assertTrue(self._wait_turn(chat_id))
        turn = chat_api.turn_manager_module.manager.get_turn(chat_id)
        self.assertEqual(turn.state, "error")
        self.assertIn("API unreachable", turn.error)

    def test_unexpected_worker_exception_publishes_turn_error(self):
        # An exception escaping run()'s own handling (e.g. a BaseException
        # subclass) must still publish a terminal event on the bus, so the
        # client's thinking indicator always clears.
        class Boom(BaseException):
            pass

        def exploding_turn(**kwargs):
            raise Boom("worker exploded")
        chat_api.chat_engine.run_chat_turn = exploding_turn
        _, created = _request(self.base + "/api/chats", "POST",
                              {"title": "T"})
        chat_id = created["id"]
        events = []
        q = chat_api.event_bus_module.bus.subscribe(chat_id)
        try:
            status, _ = _request(self.base + "/api/chats/%s/messages" % chat_id,
                                 "POST", {"text": "hi"})
            self.assertEqual(status, 202)
            self.assertTrue(self._wait_turn(chat_id))
            deadline = time.time() + 5
            while time.time() < deadline and q.empty():
                time.sleep(0.02)
            while not q.empty():
                events.append(q.get_nowait())
        finally:
            chat_api.event_bus_module.bus.unsubscribe(chat_id, q)
        turn_errors = [e for e in events if e["type"] == "turn_error"]
        self.assertEqual(len(turn_errors), 1)
        self.assertIn("worker exploded", turn_errors[0]["payload"]["error"])
        turn = chat_api.turn_manager_module.manager.get_turn(chat_id)
        self.assertEqual(turn.state, "error")


if __name__ == "__main__":
    unittest.main()
