#!/usr/bin/env python3
"""Unit tests for the /api/chats endpoints in ralphman/server.py.

The HTTP handler is exercised through a real ThreadingHTTPServer bound to
an ephemeral port; the chat turn is faked by replacing
``chat_api.chat_engine.run_chat_turn``.

Run with:  python -m unittest ralphman.tests.test_chat_endpoints -v
"""

import json
import os
import shutil
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

sys_path_hack = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
import sys
sys.path.insert(0, sys_path_hack)
sys.path.insert(0, os.path.join(sys_path_hack, "migrations"))

import chat_api  # noqa: E402
import paths  # noqa: E402
import server  # noqa: E402
import chat_engine  # noqa: E402
from chats import ChatStore  # noqa: E402

#: ``serve_forever`` poll interval for the test HTTP servers. Kept small so
#: ``shutdown()`` returns promptly; see ``test_board_api.py`` for details.
TEST_POLL_INTERVAL = 0.01

_PATH_ATTRS = ("ROOT_DIR", "GOALS_DIR", "RUNS_DIR", "FEEDER_SCRIPT",
               "FEEDER_LOG", "FEEDER_PID_FILE", "LOOP_PID_FILE",
               "INSTANCE",
               "DATA_DIR", "CHAT_DB_FILE", "chat_store",
               "settings_store")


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
    @classmethod
    def setUpClass(cls):
        # One HTTP server for the whole class: the handler resolves the
        # chat store through ``paths`` at request time, so each test's
        # ``paths.configure()`` (fresh temp dir, fresh store) is honoured
        # by the shared server. Per-test servers cost a socket bind,
        # listen, serve_forever thread and blocking shutdown per test.
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0),
                                         server.RalphManHandler)
        cls.base = "http://127.0.0.1:%d" % cls.server.server_address[1]
        # A small ``poll_interval`` keeps ``shutdown()`` responsive; the
        # 0.5s default would charge the class a flat half-second on
        # teardown. See ``test_board_api.py`` for the full rationale.
        cls.thread = threading.Thread(
            target=cls.server.serve_forever,
            kwargs={"poll_interval": TEST_POLL_INTERVAL},
            daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self._orig = {name: getattr(paths, name) for name in _PATH_ATTRS}
        self._orig_turn = chat_api.chat_engine.run_chat_turn
        # Keep every runtime file (catalogue, settings, pid/log) inside
        # the temp dir so the real data directory is never touched.
        # ``journal_mode="OFF"`` is the test-only seam (see
        # ``tools/sqlite_conn.py``): throwaway databases skip the WAL
        # close-time checkpoint. Data isolation is unchanged - every
        # test still gets its own temp dir and store.
        paths.configure(root=self.tmpdir,
                         data_dir=os.path.join(self.tmpdir, "data"),
                         journal_mode="OFF")

    def tearDown(self):
        chat_api.chat_engine.run_chat_turn = self._orig_turn
        # The turn manager is module-global; clear its turn records so
        # each test starts with no turns (per-test isolation, matching
        # the pre-shared-server behaviour where the manager was fresh).
        chat_api.turn_manager_module.manager._turns.clear()
        for name, value in self._orig.items():
            setattr(server, name, value)
        if paths.chat_store is not None:
            paths.chat_store.close()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _fake_turn(self, reply="fake reply"):
        """Replace run_chat_turn with a fake that stores a canned reply."""
        def fake_turn(*, store, chat_id, user_text, **kwargs):
            store.add_message(chat_id, "user", user_text)
            store.add_message(chat_id, "assistant", reply)
            return {"reply": reply}
        chat_api.chat_engine.run_chat_turn = fake_turn

    def _wait_turn(self, chat_id, timeout=5.0):
        """Wait until no turn is running for ``chat_id``. True if it ended."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            if not chat_api.turn_manager_module.manager.is_running(chat_id):
                return True
            time.sleep(0.02)
        return False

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
        release = threading.Event()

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
        # Goal 49: the chat record carries the latest stored usage plus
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
        # Goal F3: tool results whose tool_call_id was compacted carry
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

    # -- sending messages ---------------------------------------------------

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

    # -- reordering (goal 70) ------------------------------------------------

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
        # The global "chats" channel carried a chat_reordered event
        # (goal 78): any tab can listen there, not just the reordered
        # chat's own channel.
        reordered = [e for e in events if e["type"] == "chat_reordered"]
        self.assertEqual(len(reordered), 1)
        self.assertEqual(reordered[0]["payload"],
                         {"chatId": b["id"], "position": 2.5})

    def test_reorder_publishes_only_on_the_global_chats_channel(self):
        # Documented decision (goal 78): the per-chat publish was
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

    def test_reorder_unknown_chat_is_404(self):
        status, body = _request(self.base + "/api/chats/nope/position",
                                "POST", {"position": 1.0})
        self.assertEqual(status, 404)
        self.assertIn("error", body)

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
