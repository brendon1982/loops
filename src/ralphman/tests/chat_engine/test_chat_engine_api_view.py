#!/usr/bin/env python3
"""Well-formedness tests for the API view the chat engine builds.

The hard contract of the OpenAI-compatible message list: every
assistant ``tool_calls`` entry must have a matching ``tool``-role
message with the same ``tool_call_id`` in the SAME model call, and
vice versa — endpoints reject orphan tool calls or orphan tool
messages. Two paths can break the contract mid-turn:

* the compact branch of the batch executor rebuilds the API view from
  the store BEFORE the compact tool's own result is persisted, so the
  rebuild strips the assistant's compact ``tool_calls`` entry but
  never adds the compact result to the view;
* the turn loop rebinds ``messages`` to a fresh list at an injection
  boundary while the batch executor keeps the old list reference, so
  later batches append their tool results to an orphaned list.

Both are covered here through the ``chat_fn`` seam: the fake records
every call's message list and the assertions run on what the model's
NEXT call would have seen.

Run with:  python -m pytest ralphman/tests/chat_engine/test_chat_engine_api_view.py
"""

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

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


import ralphman.chat_engine  # noqa: E402
chat_engine = ralphman.chat_engine  # noqa: F811
from chat_engine_helpers import (  # noqa: E402
    ChatEngineTestCase,
    fake_chat_fn,
)


def _wellformed_errors(messages):
    """Return a list of contract violations in one API message list.

    Each error names the offending ``tool_call_id``: an assistant
    ``tool_calls`` entry without a later tool message (orphan call),
    or a tool message whose id never appears in any preceding
    assistant ``tool_calls`` entry (orphan tool message).
    """
    errors = []
    announced = set()
    for message in messages:
        if message["role"] == "assistant":
            for call in message.get("tool_calls") or []:
                announced.add(call["id"])
        elif message["role"] == "tool":
            if message["tool_call_id"] not in announced:
                errors.append(
                    "orphan tool message: tool_call_id=%s"
                    % message["tool_call_id"])
    for call_id in announced:
        if not any(m["role"] == "tool" and m["tool_call_id"] == call_id
                   for m in messages):
            errors.append(
                "orphan tool_calls entry: call id=%s" % call_id)
    return errors


def _write_call(call_id):
    """One ``write_file`` tool call with content unique per call id."""
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": "write_file",
                     "arguments": '{"path": "note_%s.txt", "content": "%s"}'
                     % (call_id, call_id)},
    }


def _compact_call(call_id, summary):
    """One ``compact`` tool call with the given summary."""
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": "compact",
                     "arguments": json.dumps({"summary": summary})},
    }


class _FakeQueue:
    """The injected drain seam: queued batches come out in order."""

    def __init__(self, *batches):
        self.batches = [list(b) for b in batches]
        self.calls = 0

    def __call__(self):
        self.calls += 1
        return self.batches.pop(0) if self.batches else []


class CompactResultInViewTest(ChatEngineTestCase):
    """Suspect: the compact tool's own result missing from the API view."""

    def test_compact_result_present_and_list_wellformed_mid_turn(self):
        # Turn 1 leaves one tool result to compact later.
        responses1 = [
            {"content": "", "tool_calls": [
                {"id": "call1", "type": "function",
                 "function": {"name": "read_file",
                              "arguments": '{"path": "missing.txt"}'}}]},
            {"content": "turn one done"},
        ]
        chat_fn1, _ = fake_chat_fn(responses1)
        self._turn(chat_fn1, text="first turn")

        # Turn 2: one batch calls compact and write_file. The compact
        # branch rebuilds the API view mid-batch; the compact result
        # is persisted right after. The next model call in the SAME
        # turn must see the compact result (role=tool,
        # tool_call_id=<compact call id>) and the whole list must be
        # group-consistent — the compact rebuild reads the store
        # before the compact result lands, so neither the result nor
        # the assistant's compact tool_calls entry can be dropped.
        responses2 = [
            {"content": "", "tool_calls": [
                _compact_call("callc1", "the file was missing"),
                _write_call("call2"),
            ]},
            {"content": "done"},
        ]
        chat_fn2, calls = fake_chat_fn(responses2)
        result = self._turn(chat_fn2, text="second turn")

        self.assertEqual(result["reply"], "done")
        self.assertEqual(calls["count"], 2)
        second_call = calls["all_messages"][1]
        # The compact tool's own result reaches the API view in-turn.
        compact_results = [m for m in second_call
                           if m["role"] == "tool"
                           and m.get("tool_call_id") == "callc1"]
        self.assertEqual(
            len(compact_results), 1,
            "compact result missing from the next model call: %s"
            % [m.get("tool_call_id") for m in second_call
               if m["role"] == "tool"])
        self.assertIn("tool result(s)", compact_results[0]["content"])
        # The companion write_file result is present too.
        write_results = [m for m in second_call
                         if m["role"] == "tool"
                         and m.get("tool_call_id") == "call2"]
        self.assertEqual(len(write_results), 1)
        # Well-formedness: no orphan tool_calls entry, no orphan tool
        # message in the next model call.
        self.assertEqual(_wellformed_errors(second_call), [])
        # The stored transcript is unaffected by the fix (the
        # compaction record and the results all persisted).
        stored = self.store.list_messages(self.chat["id"])
        self.assertEqual(len([m for m in stored
                              if m["role"] == "tool"
                              and m["tool_call_id"] == "callc1"]), 1)


class InjectionRebindTest(ChatEngineTestCase):
    """Suspect: the turn loop rebinds ``messages`` at injection points."""

    def test_injection_before_batch_keeps_later_results_in_view(self):
        # A queued message is injected at the loop top (before the
        # first model call — the API-view list is still the one built
        # at turn start, so the rebind there is the load-bearing one),
        # then the model runs a tool batch. The batch executor must
        # append its tool result to the SAME list the loop passes to
        # the next model call.
        queue = _FakeQueue([{"text": "mid-turn note"}])
        responses = [
            {"content": "", "tool_calls": [_write_call("call1")]},
            {"content": "done"},
        ]
        chat_fn, calls = fake_chat_fn(responses)
        result = self._turn(chat_fn, drain_queued=queue,
                            clear_stop_flag=lambda: None)

        self.assertEqual(result["reply"], "done")
        self.assertEqual(calls["count"], 2)
        second_call = calls["all_messages"][1]
        # The injected user message reached the model.
        self.assertIn("mid-turn note",
                      [m.get("content") for m in second_call
                       if m["role"] == "user"])
        # The batch's tool result reached the model's next call.
        tool_ids = [m.get("tool_call_id") for m in second_call
                    if m["role"] == "tool"]
        self.assertEqual(
            tool_ids, ["call1"],
            "batch tool result lost after an injection rebind")
        self.assertEqual(_wellformed_errors(second_call), [])

    def test_injection_after_batch_keeps_second_batch_results_in_view(self):
        # The queued message arrives while the first model call is in
        # flight; it is injected at the post-batch boundary, which
        # rebinds the loop's list. The second batch's tool results
        # must still reach the third model call.
        queue = _FakeQueue()
        responses = [
            {"content": "", "tool_calls": [_write_call("call1")]},
            {"content": "", "tool_calls": [_write_call("call2")]},
            {"content": "done"},
        ]

        # The fake records every call's message list (snapshot copy)
        # and enqueues the record after the first model call returns.
        calls_holder = []
        state = {"count": 0}

        def wrapped(base_url, api_key, model, messages, **kwargs):
            state["count"] += 1
            calls_holder.append(list(messages))
            response = responses[
                min(state["count"] - 1, len(responses) - 1)]
            if state["count"] == 1:
                queue.batches.append([{"text": "post-batch note"}])
            return response

        result = self._turn(wrapped, drain_queued=queue,
                            clear_stop_flag=lambda: None)

        self.assertEqual(result["reply"], "done")
        self.assertEqual(state["count"], 3)
        # Third call: both batches' tool results AND the injected
        # message are visible.
        third_call = calls_holder[2]
        tool_ids = [m.get("tool_call_id") for m in third_call
                    if m["role"] == "tool"]
        self.assertEqual(
            tool_ids, ["call1", "call2"],
            "later batch tool results lost after an injection rebind")
        self.assertIn("post-batch note",
                      [m.get("content") for m in third_call
                       if m["role"] == "user"])
        self.assertEqual(_wellformed_errors(third_call), [])


if __name__ == "__main__":
    unittest.main()
