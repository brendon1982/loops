#!/usr/bin/env python3
"""Unit tests for the per-chat subagent read endpoints and the
live append publish.

Covers ``GET /api/chats/<id>/subagent-runs`` (the chat's run records,
including finished ones, oldest start first) and
``GET /api/chats/<id>/subagent-runs/<run>/events`` (paged
``after_seq``/``limit``, ``afterSeq``/``lastSeq``/``events`` response
discipline mirroring ``card_events``, server-side projection of the
message rows into the canonical event-view shape). Plus the live
seam: appending a run message publishes one ``subagent_message``
event on the parent chat's channel with the projected row embedded,
and other chats' events never reach a chat's subscribers.

The HTTP handler is a real ThreadingHTTPServer (``ChatEndpointsTest``
base); the chat store resolves through ``paths`` at request time.

Run with:  python -m unittest ralphman.tests.chat_engine.test_chat_endpoints_subagents -v
"""

import os
import queue
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# Importing the helper first sets up sys.path for the ralphman modules.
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
from ralphman.migrations import board_migrations  # noqa: E402,F401  (registers the schemas)
from ralphman.migrations import chat_migrations  # noqa: E402,F401  (registers the schemas)
import ralphman.events as event_bus_module  # noqa: E402
events = event_bus_module  # noqa: F811  # noqa: E402
import ralphman.paths  # noqa: E402,F401
paths = ralphman.paths  # noqa: F811

#: Projection wire-model keys every event row carries.
EVENT_KEYS = {"seq", "run_id", "iteration", "kind", "step", "payload",
              "created"}


def _openai_call(call_id, name="lookup", arguments=None):
    """One OpenAI-shaped assistant tool call (the runner's storage
    dialect; the projection flattens it)."""
    import json
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": name,
                     "arguments": json.dumps(arguments or {"q": "x"})},
    }


class ChatSubagentEndpointsTest(ChatEndpointsTest):

    def setUp(self):
        super().setUp()
        self.store = paths.get_chat_store()
        self.chat_id = self.store.create_chat("A")["id"]

    def _make_chat(self, title):
        return self.store.create_chat(title)["id"]

    def _subscribe(self, channel):
        queue_ = event_bus_module.bus.subscribe(channel)
        self.addCleanup(event_bus_module.bus.unsubscribe, channel, queue_)
        return queue_

    def _drain(self, queue_, timeout=5.0):
        """Drain everything the queue currently holds (blocking on the
        first item, then non-blocking until quiet)."""
        items = []
        first = queue_.get(timeout=timeout)
        items.append(first)
        while True:
            try:
                items.append(queue_.get_nowait())
            except queue.Empty:
                return items

    def _make_run(self, chat_id=None, **kwargs):
        return self.store.create_subagent_run(
            chat_id or self.chat_id, kwargs.pop("brief", "brief"), **kwargs)

    # -- runs list endpoint ------------------------------------------------

    def test_runs_endpoint_lists_runs_oldest_first_including_finished(self):
        run_a = self._make_run(brief="one")
        run_b = self._make_run(brief="two", label="scout")
        self.store.finish_subagent_run(run_b["id"], "complete",
                                       report={"summary": "done"})
        status, body = _request(
            self.base + "/api/chats/%s/subagent-runs" % self.chat_id)
        self.assertEqual(status, 200)
        runs = body["runs"]
        self.assertEqual([r["id"] for r in runs],
                         [run_a["id"], run_b["id"]])
        self.assertEqual([r["brief"] for r in runs], ["one", "two"])
        self.assertEqual(runs[1]["label"], "scout")
        self.assertEqual(runs[1]["status"], "complete")
        self.assertEqual(runs[1]["report"], {"summary": "done"})

    def test_runs_endpoint_is_scoped_per_chat(self):
        other = self._make_chat("B")
        mine = self._make_run()
        theirs = self._make_run(chat_id=other)
        status, body = _request(
            self.base + "/api/chats/%s/subagent-runs" % self.chat_id)
        self.assertEqual(status, 200)
        self.assertEqual([r["id"] for r in body["runs"]], [mine["id"]])
        self.assertNotEqual([r["id"] for r in body["runs"]],
                            [theirs["id"]])

    def test_runs_endpoint_empty_chat_and_unknown_chat(self):
        status, body = _request(
            self.base + "/api/chats/%s/subagent-runs" % self.chat_id)
        self.assertEqual(status, 200)
        self.assertEqual(body["runs"], [])
        status, _ = _request(
            self.base + "/api/chats/nope/subagent-runs")
        self.assertEqual(status, 404)

    # -- events endpoint: paging and response shape ------------------------

    def test_events_endpoint_shape_mirrors_card_events_contract(self):
        run = self._make_run()
        self.store.append_subagent_message(run["id"], "user", "task")
        status, body = _request(
            self.base + "/api/chats/%s/subagent-runs/%s/events"
            % (self.chat_id, run["id"]))
        self.assertEqual(status, 200)
        self.assertEqual(body["runId"], run["id"])
        self.assertEqual(body["chatId"], self.chat_id)
        self.assertEqual(body["afterSeq"], 0)
        self.assertEqual(len(body["events"]), 1)
        self.assertEqual(body["lastSeq"], body["events"][0]["seq"])
        # Empty page: lastSeq falls back to afterSeq.
        status, body = _request(
            self.base + "/api/chats/%s/subagent-runs/%s/events"
            "?after_seq=%d" % (self.chat_id, run["id"], body["lastSeq"]))
        self.assertEqual(status, 200)
        self.assertEqual(body["events"], [])
        self.assertEqual(body["lastSeq"], body["afterSeq"])

    def test_events_endpoint_pages_after_seq(self):
        run = self._make_run()
        seqs = [self.store.append_subagent_message(
            run["id"], "user", "m%d" % i)["seq"] for i in range(4)]
        base_url = ("/api/chats/%s/subagent-runs/%s/events"
                    % (self.chat_id, run["id"]))
        status, body = _request(self.base + base_url)
        self.assertEqual([e["seq"] for e in body["events"]], seqs)
        status, body = _request(self.base + base_url + "?after_seq=%d"
                                % seqs[1])
        self.assertEqual([e["seq"] for e in body["events"]], seqs[2:])
        status, body = _request(self.base + base_url + "?limit=2")
        self.assertEqual([e["seq"] for e in body["events"]], seqs[:2])
        self.assertEqual(body["lastSeq"], seqs[1])

    def test_events_endpoint_unknown_run_or_chat_is_404(self):
        base_url = self.base + "/api/chats/%s/subagent-runs/nope/events" \
            % self.chat_id
        status, _ = _request(base_url)
        self.assertEqual(status, 404)
        other = self._make_chat("B")
        run = self._make_run(chat_id=other)
        # A cross-chat run id is a 404 (no existence leak).
        status, _ = _request(
            self.base + "/api/chats/%s/subagent-runs/%s/events"
            % (self.chat_id, run["id"]))
        self.assertEqual(status, 404)
        status, _ = _request(
            self.base + "/api/chats/nope/subagent-runs/%s/events"
            % run["id"])
        self.assertEqual(status, 404)

    def test_events_endpoint_rejects_negative_parameters(self):
        run = self._make_run()
        base_url = (self.base + "/api/chats/%s/subagent-runs/%s/events"
                    % (self.chat_id, run["id"]))
        status, _ = _request(base_url + "?after_seq=-1")
        self.assertEqual(status, 400)
        status, _ = _request(base_url + "?limit=-5")
        self.assertEqual(status, 400)
        status, _ = _request(base_url + "?limit=abc")
        self.assertEqual(status, 400)

    # -- projection correctness -------------------------------------------

    def test_projection_kinds_and_payloads(self):
        run = self._make_run()
        user = self.store.append_subagent_message(run["id"], "user",
                                                  "do the thing")
        assistant = self.store.append_subagent_message(
            run["id"], "assistant", "calling a tool",
            tool_calls=[_openai_call("call_1")],
            usage={"prompt_tokens": 10, "completion_tokens": 3})
        tool = self.store.append_subagent_message(
            run["id"], "tool", "tool output", tool_call_id="call_1")
        final = self.store.append_subagent_message(
            run["id"], "assistant", "done",
            usage={"prompt_tokens": 10, "completion_tokens": 5})
        seqs = [user["seq"], assistant["seq"], tool["seq"], final["seq"]]
        status, body = _request(
            self.base + "/api/chats/%s/subagent-runs/%s/events"
            % (self.chat_id, run["id"]))
        events = body["events"]
        kinds = [e["kind"] for e in events]
        self.assertEqual(kinds, ["user_message", "model_message",
                                 "tool_result", "model_message"])
        for event in events:
            self.assertEqual(set(event), EVENT_KEYS)
            self.assertEqual(event["run_id"], run["id"])
            self.assertIsNone(event["step"])
        self.assertEqual([e["seq"] for e in events], seqs)
        # Assistant row: content + flattened call + usage.
        self.assertEqual(events[1]["payload"]["content"], "calling a tool")
        self.assertEqual(events[1]["payload"]["tool_calls"],
                         [{"name": "lookup", "arguments": '{"q": "x"}'}])
        self.assertEqual(events[1]["payload"]["usage"],
                         {"prompt_tokens": 10, "completion_tokens": 3})
        # Tool row: the result text under ``result``.
        self.assertEqual(events[2]["payload"], {"result": "tool output"})
        # A plain assistant row carries no tool_calls key at all.
        self.assertNotIn("tool_calls", events[3]["payload"])
        self.assertEqual(events[3]["payload"]["content"], "done")

    def test_iteration_counts_assistant_rows_independently_of_page(self):
        """Every assistant row advances the iteration; a row's
        numbering is identical whether read whole or paged."""
        run = self._make_run()
        for i in range(2):
            self.store.append_subagent_message(run["id"], "assistant",
                                               "reply %d" % i,
                                               tool_calls=[
                                                   _openai_call("c%d" % i)])
            self.store.append_subagent_message(run["id"], "tool",
                                               "result %d" % i,
                                               tool_call_id="c%d" % i)
        url = ("/api/chats/%s/subagent-runs/%s/events"
               % (self.chat_id, run["id"]))
        status, whole = _request(self.base + url)
        iterations = [e["iteration"] for e in whole["events"]]
        # Rows at/before the first model call: iteration 0; between
        # the two model calls: iteration 1; after the second: 2.
        self.assertEqual(iterations, [1, 1, 2, 2])
        # Paged from the middle: the same numbering, not page-local.
        first_seq = whole["events"][0]["seq"]
        status, paged = _request(self.base + url + "?after_seq=%d"
                                 % first_seq)
        self.assertEqual([e["iteration"] for e in paged["events"]],
                         iterations[1:])

    # -- live publish seam --------------------------------------------------

    def test_append_publishes_projected_event_on_chat_channel(self):
        run = self._make_run()
        queue_ = self._subscribe(self.chat_id)
        message = self.store.append_subagent_message(
            run["id"], "assistant", "on it",
            tool_calls=[_openai_call("call_1")])
        (event,) = self._drain(queue_)
        self.assertEqual(event["type"], "subagent_message")
        self.assertEqual(event["chatId"], self.chat_id)
        payload = event["payload"]
        self.assertEqual(payload["chatId"], self.chat_id)
        self.assertEqual(payload["runId"], run["id"])
        projected = payload["event"]
        self.assertEqual(set(projected), EVENT_KEYS)
        self.assertEqual(projected["seq"], message["seq"])
        self.assertEqual(projected["kind"], "model_message")
        self.assertEqual(projected["payload"]["tool_calls"],
                         [{"name": "lookup", "arguments": '{"q": "x"}'}])
        # The iteration on the pushed row matches the read-time view.
        self.assertEqual(projected["iteration"], 1)

    def test_append_to_one_chat_never_touches_another_chat(self):
        chat_b = self._make_chat("B")
        run_a = self._make_run()
        run_b = self._make_run(chat_id=chat_b)
        queue_a = self._subscribe(self.chat_id)
        queue_b = self._subscribe(chat_b)
        self.store.append_subagent_message(
            run_a["id"], "assistant", "for A")
        (event,) = self._drain(queue_a)
        self.assertEqual(event["payload"]["runId"], run_a["id"])
        self.assertEqual(event["payload"]["chatId"], self.chat_id)
        # Chat B's subscribers saw nothing from chat A's append.
        with self.assertRaises(queue.Empty):
            queue_b.get_nowait()
        # The mirror direction holds too.
        self.store.append_subagent_message(run_b["id"], "assistant",
                                           "for B")
        (event,) = self._drain(queue_b)
        self.assertEqual(event["payload"]["chatId"], chat_b)
        with self.assertRaises(queue.Empty):
            queue_a.get_nowait()

    def test_chat_message_appends_do_not_publish_subagent_events(self):
        """The seam is subagent-appends only: the chat's own message
        path publishes nothing on the subagent event type."""
        queue_ = self._subscribe(self.chat_id)
        self.store.add_message(self.chat_id, "assistant", "plain turn")
        with self.assertRaises(queue.Empty):
            queue_.get_nowait()


if __name__ == "__main__":
    unittest.main()
