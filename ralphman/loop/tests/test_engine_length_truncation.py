"""Length-truncation nudge tests for the loop step loop.

A turn whose ``finish_reason`` is ``"length"`` and that produced no
tool calls is truncated at the token cap: the loop must log the
truncation, nudge the model to retry with a bounded counter, and give
up with ``length_truncated_gave_up`` after the cap. A ``"stop"`` turn
must never trigger the nudge, and a ``"length"`` turn whose tool calls
came through is valid — no retry.

Run with:  python -m unittest ralphman.loop.tests.test_engine_length_truncation -v
"""

from __future__ import annotations

import sys
import unittest

from ralphman.loop.engine import run_loop  # noqa: E402
from ralphman.loop.sinks import MemorySink  # noqa: E402

from ralphman.loop.tests.engine_test_base import GOAL, EngineTestBase  # noqa: E402
from ralphman.loop.tests.fakes import FakeChat, tool_call  # noqa: E402


class TestLengthTruncation(EngineTestBase):
    """``finish_reason == "length"`` text-only turns get a bounded nudge."""


    def test_length_without_tool_calls_is_retried(self):
        sink = MemorySink()
        chat = FakeChat([
            {"content": "partial answer", "tool_calls": [],
             "finish_reason": "length"},
            {"content": "<promise>COMPLETE</promise>", "tool_calls": [],
             "finish_reason": "stop"},
        ])
        with self.assertLogs("ralphman.loop.steps", level="WARNING") as cap:
            result = run_loop(GOAL, self.workspace, sink, self.settings(),
                              chat=chat)
        self.assertEqual(result.status, "complete")
        self.assertIsNotNone(sink.find("length_truncated", 1))
        self.assertEqual(
            len([r for r in cap.output
                 if "truncated at the token cap" in r]), 1)
        # The nudge must reach the model on the retry turn: the second
        # call's message list contains the truncated assistant message
        # followed by the user nudge.
        retry_messages = chat.calls[1]
        nudges = [m for m in retry_messages
                  if m["role"] == "user"
                  and "cut off" in (m.get("content") or "")]
        self.assertEqual(len(nudges), 1)
        nudge_index = retry_messages.index(nudges[0])
        self.assertEqual(retry_messages[nudge_index - 1]["role"], "assistant")
        self.assertEqual(retry_messages[nudge_index - 1]["content"],
                         "partial answer")

    def test_length_truncated_gives_up_after_limit(self):
        sink = MemorySink()
        chat = FakeChat([{"content": "partial answer", "tool_calls": [],
                          "finish_reason": "length"}])
        with self.assertLogs("ralphman.loop.steps", level="WARNING"):
            run_loop(GOAL, self.workspace, sink,
                     self.settings(max_steps=8), chat=chat)
        # The iteration ends with no_action, but only after the retries
        # are exhausted (1 initial + 2 retries = 3 truncated turns).
        retries = [e for e in sink.events
                   if e["kind"] == "length_truncated"
                   and e["iteration"] == 1]
        self.assertEqual(len(retries), 2)
        self.assertIsNotNone(sink.find("length_truncated_gave_up", 1))

    def test_stop_does_not_trigger_the_length_nudge(self):
        sink = MemorySink()
        chat = FakeChat([
            {"content": "nothing actionable", "tool_calls": [],
             "finish_reason": "stop"},
        ])
        with self.assertNoLogs("ralphman.loop.steps", level="WARNING"):
            run_loop(GOAL, self.workspace, sink, self.settings(),
                     chat=chat)
        self.assertIsNone(sink.find("length_truncated", 1))
        self.assertIsNone(sink.find("length_truncated_gave_up", 1))
        self.assertIsNotNone(sink.find("no_action", 1))

    def test_length_with_tool_calls_does_not_retry(self):
        sink = MemorySink()
        chat = FakeChat([
            {"content": "", "tool_calls": [
                tool_call("c1", "read_file", {"path": "GOAL.md"})],
             "finish_reason": "length"},
            {"content": "<promise>COMPLETE</promise>", "tool_calls": [],
             "finish_reason": "stop"},
        ])
        with self.assertLogs("ralphman.loop.steps", level="WARNING") as cap:
            result = run_loop(GOAL, self.workspace, sink, self.settings(),
                              chat=chat)
        self.assertEqual(result.status, "complete")
        # The warning still fires (the truncation is surfaced), but the
        # valid tool calls are executed: exactly one chat call per turn,
        # no retry, no nudge events.
        self.assertEqual(len(chat.calls), 2)
        self.assertEqual(
            len([r for r in cap.output
                 if "truncated at the token cap" in r]), 1)
        self.assertIsNone(sink.find("length_truncated", 1))
        self.assertIsNotNone(sink.find("tool_call", 1))


if __name__ == "__main__":
    unittest.main()
