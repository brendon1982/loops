#!/usr/bin/env python3
"""Unit tests for the chat message/turn endpoints in ralphman/server.py.

Covers sending messages, stopping turns, and turn failure handling via
``/api/chats/<id>/messages`` and ``/api/chats/<id>/stop``.

Split out of the former ``test_chat_endpoints.py``; shared fixtures live
in ``chat_endpoints_helpers.py``.

Run with:  python -m unittest ralphman.tests.test_chat_endpoints_messages -v
"""

import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# Importing the helper first sets up sys.path for the ralphman modules.
from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from chat_endpoints_helpers import ChatEndpointsTest, _request  # noqa: F401
import chat_api  # noqa: E402,F401
import chat_engine  # noqa: E402,F401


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

    def test_send_forwards_board_limit_settings_to_turn(self):
        # chat_api must read boardQueryLimit / boardSearchLimit from the
        # settings and pass them into run_chat_turn as query_limit /
        # search_limit.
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

    def test_double_send_while_turn_running_is_409(self):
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
        # A second send while the first turn runs must be rejected.
        status, body = _request(self.base + "/api/chats/%s/messages" % chat_id,
                                "POST", {"text": "again"})
        self.assertEqual(status, 409)
        self.assertIn("error", body)
        # Stop the turn, then it must finish as cancelled.
        status, body = _request(self.base + "/api/chats/%s/stop" % chat_id,
                                "POST", {})
        self.assertEqual(status, 200)
        self.assertTrue(self._wait_turn(chat_id))
        turn = chat_api.turn_manager_module.manager.get_turn(chat_id)
        self.assertEqual(turn.state, "cancelled")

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