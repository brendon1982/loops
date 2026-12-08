#!/usr/bin/env python3
"""Unit tests for the /api/chats endpoints in ralphman/server.py.

The HTTP handler is exercised through a real ThreadingHTTPServer bound to
an ephemeral port; the chat turn is faked by replacing
``server.chat_engine.run_chat_turn``.

Run with:  python -m unittest ralphman.tests.test_chat_endpoints -v
"""

import json
import os
import shutil
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

sys_path_hack = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
import sys
sys.path.insert(0, sys_path_hack)

import server  # noqa: E402
from chats import ChatStore  # noqa: E402

_PATH_ATTRS = ("ROOT_DIR", "GOALS_DIR", "RUNS_DIR", "FEEDER_SCRIPT",
               "FEEDER_LOG", "FEEDER_PID_FILE", "LOOP_PID_FILE",
               "GOAL_FILE", "PROGRESS_FILE", "SETTINGS_FILE", "INSTANCE",
               "CHAT_DB_FILE", "chat_store")


def _request(url, method="GET", body=None):
    """Perform an HTTP request; returns (status, parsed_json_body)."""
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


class ChatEndpointsTest(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self._orig = {name: getattr(server, name) for name in _PATH_ATTRS}
        self._orig_turn = server.chat_engine.run_chat_turn
        server.configure(root=self.tmpdir)
        # Keep the catalogue inside the temp dir.
        server.CHAT_DB_FILE = os.path.join(self.tmpdir, "chats.db")
        server.chat_store = ChatStore(server.CHAT_DB_FILE)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0),
                                          server.RalphManHandler)
        self.base = "http://127.0.0.1:%d" % self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever,
                                       daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        server.chat_engine.run_chat_turn = self._orig_turn
        for name, value in self._orig.items():
            setattr(server, name, value)
        server.chat_store.close()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _fake_turn(self, reply="fake reply"):
        """Replace run_chat_turn with a fake that stores a canned reply."""
        def fake_turn(*, store, chat_id, user_text, **kwargs):
            store.add_message(chat_id, "user", user_text)
            store.add_message(chat_id, "assistant", reply)
            return {"reply": reply}
        server.chat_engine.run_chat_turn = fake_turn

    # -- catalogue ---------------------------------------------------------

    def test_list_chats_starts_empty(self):
        status, body = _request(self.base + "/api/chats")
        self.assertEqual(status, 200)
        self.assertEqual(body["chats"], [])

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
        server.chat_store.add_message(chat_id, "user", "old")
        server.chat_store.add_message(chat_id, "assistant", "new")
        status, body = _request(self.base + "/api/chats/" + chat_id)
        self.assertEqual(status, 200)
        self.assertEqual([m["content"] for m in body["messages"]],
                         ["old", "new"])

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
        server.chat_store.list_messages(chat_id)
        status, body = _request(self.base + "/api/chats/" + chat_id, "DELETE")
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        path = os.path.join(self.tmpdir, "chats", "chat-%s.db" % chat_id)
        self.assertFalse(os.path.exists(path))

    def test_delete_unknown_chat_is_404(self):
        status, _ = _request(self.base + "/api/chats/nope", "DELETE")
        self.assertEqual(status, 404)

    # -- sending messages ---------------------------------------------------

    def test_send_message_runs_turn_and_returns_chat(self):
        self._fake_turn("pong")
        _, created = _request(self.base + "/api/chats", "POST",
                              {"title": "T"})
        chat_id = created["id"]
        status, body = _request(self.base + "/api/chats/%s/messages" % chat_id,
                                "POST", {"text": "ping"})
        self.assertEqual(status, 200)
        contents = [m["content"] for m in body["messages"]]
        self.assertEqual(contents, ["ping", "pong"])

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

    def test_turn_failure_is_502(self):
        def failing_turn(**kwargs):
            raise RuntimeError("API unreachable")
        server.chat_engine.run_chat_turn = failing_turn
        _, created = _request(self.base + "/api/chats", "POST",
                              {"title": "T"})
        chat_id = created["id"]
        status, body = _request(self.base + "/api/chats/%s/messages" % chat_id,
                                "POST", {"text": "hi"})
        self.assertEqual(status, 502)
        self.assertIn("API unreachable", body["error"])


if __name__ == "__main__":
    unittest.main()
