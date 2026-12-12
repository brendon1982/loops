"""Agent runner usage/token reporting tests.

Mirrors the loop engine's test style (``ralphman/loop/tests/test_engine``)
with the fake chat client from ``ralphman/loop/tests/fakes.py``.

Run with:  python -m unittest ralphman.agent.tests.test_runner_tokens -v
"""

from __future__ import annotations

import os
import sys
import threading

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "..", ".."))

from ralphman.agent.runner import run_agent  # noqa: E402
from ralphman.loop.sinks import MemorySink  # noqa: E402

from ralphman.loop.tests.fakes import FakeChat, tool_call  # noqa: E402

from ralphman.agent.tests.runner_test_base import (  # noqa: E402
    GOAL, INSTRUCTIONS, RunnerTestBase,
)


class TestUsageInModelMessage(RunnerTestBase):
    """The ``model_message`` payload carries the chat's usage (or None)."""

    USAGE = {"prompt_tokens": 11, "completion_tokens": 7,
             "total_tokens": 18}

    def test_usage_is_carried_when_present(self):
        sink = MemorySink()
        chat = FakeChat([
            {"content": "done", "tool_calls": [], "usage": self.USAGE},
        ])
        result = self.run_agent(chat, sink)

        self.assertEqual(result.status, "complete")
        event = sink.find("model_message")
        self.assertEqual(event["payload"]["usage"], self.USAGE)

    def test_usage_is_none_when_absent(self):
        sink = MemorySink()
        chat = FakeChat([{"content": "done", "tool_calls": []}])
        result = self.run_agent(chat, sink)

        self.assertEqual(result.status, "complete")
        event = sink.find("model_message")
        # The key is present with value None (api_client contract).
        self.assertIn("usage", event["payload"])
        self.assertIsNone(event["payload"]["usage"])
        # Nothing else changed.
        self.assertEqual(event["payload"]["content"], "done")
        self.assertEqual(event["payload"]["tool_calls"], [])


class TestResultTokenTotals(RunnerTestBase):
    """``AgentResult.tokens`` is the run's summed completion tokens.

    Goal 65 regression: the coordinator used to write the run's
    *iteration count* into the pipeline step's ``tokens`` column, so
    every step line reported iterations as tokens. Goal T2 tightened
    the arithmetic: the total is ``completion_tokens`` summed across
    model calls only — prompt tokens are the running context, re-sent
    on every call, and are never summed. The coordinator passes the
    runner's total through unchanged.
    """

    def test_tokens_sum_across_every_model_call(self):
        sink = MemorySink()
        chat = FakeChat([
            {"content": "", "tool_calls": [
                tool_call("c1", "read_file", {"path": "GOAL.md"})],
             "usage": {"prompt_tokens": 100, "completion_tokens": 20}},
            {"content": "done", "tool_calls": [],
             "usage": {"prompt_tokens": 300, "completion_tokens": 50}},
        ])
        result = self.run_agent(chat, sink)

        self.assertEqual(result.status, "complete")
        # Completion only: 20 + 50 across the two model calls — the
        # prompts (100, 300) are the growing context, never summed.
        self.assertEqual(result.tokens, 70)
        self.assertEqual(result.iterations, 1)

    def test_tokens_span_multiple_iterations(self):
        sink = MemorySink()
        chat = FakeChat([
            {"content": "", "tool_calls": [
                tool_call("c1", "read_file", {"path": "GOAL.md"})],
             "usage": {"prompt_tokens": 10, "completion_tokens": 5}},
            {"content": "done", "tool_calls": [],
             "usage": {"prompt_tokens": 20, "completion_tokens": 5}},
        ])
        result = self.run_agent(chat, sink, max_iterations=2, max_steps=4)

        self.assertEqual(result.status, "complete")
        self.assertEqual(result.iterations, 1)
        # Completion only: 5 + 5 across the two calls (prompts 10 and
        # 20 are the growing context, never summed).
        self.assertEqual(result.tokens, 10)

    def test_tokens_are_none_without_usage(self):
        sink = MemorySink()
        chat = FakeChat([{"content": "done", "tool_calls": []}])
        result = self.run_agent(chat, sink)

        self.assertEqual(result.status, "complete")
        self.assertIsNone(result.tokens)

    def test_malformed_usage_is_skipped(self):
        sink = MemorySink()
        chat = FakeChat([
            {"content": "", "tool_calls": [
                tool_call("c1", "read_file", {"path": "GOAL.md"})],
             "usage": {"prompt_tokens": "lots",
                       "completion_tokens": None}},
            {"content": "done", "tool_calls": [],
             "usage": {"prompt_tokens": 7, "completion_tokens": 3}},
        ])
        result = self.run_agent(chat, sink)

        self.assertEqual(result.status, "complete")
        # The malformed call contributes nothing; only the second
        # call's completion (3) counts.
        self.assertEqual(result.tokens, 3)

    def test_tokens_are_reported_on_the_failed_paths(self):
        # Empty response.
        chat = FakeChat([{"content": "", "tool_calls": [],
                          "usage": {"prompt_tokens": 4, "completion_tokens": 1}}])
        result = self.run_agent(chat, MemorySink())
        self.assertEqual(result.status, "failed")
        # Completion only: 1, not 5.
        self.assertEqual(result.tokens, 1)

        # Step cap exhausted: the last scripted reply repeats, so every
        # step is one call at 10 tokens each (prompt 6 + completion 4).
        chat = FakeChat([{"content": "", "tool_calls": [
            tool_call("c1", "read_file", {"path": "missing.txt"})],
            "usage": {"prompt_tokens": 6, "completion_tokens": 4}}])
        result = self.run_agent(chat, MemorySink(), max_steps=2)
        self.assertEqual(result.status, "failed")
        # Completion only: 4 per call, six calls = 24 (the old
        # prompt-inclusive summing reported 60).
        self.assertEqual(result.tokens, 24)

        # Iteration cap exhausted: one call per iteration, two
        # iterations, 2 tokens each.
        chat = FakeChat([{"content": "", "tool_calls": [
            tool_call("c1", "read_file", {"path": "missing.txt"})],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1}}])
        result = self.run_agent(chat, MemorySink(), max_iterations=2,
                                max_steps=1)
        self.assertEqual(result.status, "failed")
        # Completion only: 1 per call, two calls.
        self.assertEqual(result.tokens, 2)

    def test_tokens_are_reported_when_stopped(self):
        sink = MemorySink()
        cancel = threading.Event()

        class CancelOnSecondTurn:
            def __init__(self):
                self.index = 0

            def __call__(self, messages):
                self.index += 1
                if self.index == 1:
                    cancel.set()
                    return {"content": "", "tool_calls": [
                        tool_call("c1", "read_file",
                                  {"path": "missing.txt"})],
                        "usage": {"prompt_tokens": 11, "completion_tokens": 1}}
                return {"content": "done", "tool_calls": []}

        result = run_agent(
            GOAL, INSTRUCTIONS, sink, self.settings(),
            cancel_event=cancel, workspace=self.workspace,
            chat=CancelOnSecondTurn(),
            shell=["sh", "-c"], shell_kind="posix", shell_label="sh -c",
        )

        self.assertEqual(result.status, "stopped")
        # Completion only: 1, not 12.
        self.assertEqual(result.tokens, 1)


if __name__ == "__main__":
    import unittest

    unittest.main()
