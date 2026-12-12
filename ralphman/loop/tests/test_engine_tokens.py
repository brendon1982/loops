"""Engine token-accounting tests: usage on ``model_message`` payloads
and per-iteration completion-token totals.

Run with:  python -m unittest ralphman.loop.tests.test_engine_tokens -v
"""

from __future__ import annotations

import sys

from ralphman.loop.engine import run_loop  # noqa: E402
from ralphman.loop.sinks import MemorySink  # noqa: E402

from ralphman.loop.tests.engine_test_base import GOAL, EngineTestBase  # noqa: E402
from ralphman.loop.tests.fakes import FakeChat, tool_call  # noqa: E402


class TestUsageInModelMessage(EngineTestBase):
    """The ``model_message`` payload carries the chat's usage (or None)."""

    USAGE = {"prompt_tokens": 11, "completion_tokens": 7,
             "total_tokens": 18}

    def test_usage_is_carried_when_present(self):
        sink = MemorySink()
        chat = FakeChat([
            {"content": "<promise>COMPLETE</promise>", "tool_calls": [],
             "usage": self.USAGE},
        ])
        result = run_loop(GOAL, self.workspace, sink, self.settings(),
                          chat=chat)

        self.assertEqual(result.status, "complete")
        event = sink.find("model_message", 1)
        self.assertEqual(event["payload"]["usage"], self.USAGE)

    def test_usage_is_none_when_absent(self):
        sink = MemorySink()
        chat = FakeChat([
            {"content": "<promise>COMPLETE</promise>", "tool_calls": []},
        ])
        result = run_loop(GOAL, self.workspace, sink, self.settings(),
                          chat=chat)

        self.assertEqual(result.status, "complete")
        event = sink.find("model_message", 1)
        # The key is present with value None (api_client contract).
        self.assertIn("usage", event["payload"])
        self.assertIsNone(event["payload"]["usage"])
        # Nothing else changed.
        self.assertEqual(event["payload"]["content"],
                         "<promise>COMPLETE</promise>")
        self.assertEqual(event["payload"]["tool_calls"], [])


class TestIterationTokenTotals(EngineTestBase):
    """``iteration_finish`` receives the iteration's summed completion
    tokens (goal T2 — completion-only; prompt tokens are the running
    context, re-sent on every call, and are never summed)."""

    USAGE_A = {"prompt_tokens": 100, "completion_tokens": 20,
               "total_tokens": 120}
    USAGE_B = {"prompt_tokens": 300, "completion_tokens": 50,
               "total_tokens": 350}

    def test_total_is_passed_to_iteration_finish(self):
        sink = MemorySink()
        chat = FakeChat([
            {"content": "<promise>COMPLETE</promise>", "tool_calls": [],
             "usage": self.USAGE_A},
        ])
        result = run_loop(GOAL, self.workspace, sink, self.settings(),
                          chat=chat)

        self.assertEqual(result.status, "complete")
        self.assertEqual(len(sink.iterations), 1)
        # Completion only: 20, not 120 (prompt 100 is not counted).
        self.assertEqual(sink.iterations[0]["tokens"], 20)

    def test_total_spans_multiple_steps_in_one_iteration(self):
        sink = MemorySink()
        chat = FakeChat([
            {"content": "", "tool_calls": [
                tool_call("c1", "read_file", {"path": "GOAL.md"})],
             "usage": self.USAGE_A},
            {"content": "<promise>COMPLETE</promise>", "tool_calls": [],
             "usage": self.USAGE_B},
        ])
        result = run_loop(GOAL, self.workspace, sink, self.settings(),
                          chat=chat)

        self.assertEqual(result.status, "complete")
        self.assertEqual(result.iterations, 1)
        # Completion only: 20 (step 1) + 50 (step 2) = 70. The prompts
        # (100, then 300) are the growing context and are never summed.
        self.assertEqual(sink.iterations[0]["tokens"], 70)

    def test_tokens_none_when_no_call_reports_usage(self):
        sink = MemorySink()
        chat = FakeChat([
            {"content": "<promise>COMPLETE</promise>", "tool_calls": []},
        ])
        result = run_loop(GOAL, self.workspace, sink, self.settings(),
                          chat=chat)

        self.assertEqual(result.status, "complete")
        self.assertIsNone(sink.iterations[0]["tokens"])

    def test_malformed_usage_is_skipped(self):
        sink = MemorySink()
        chat = FakeChat([
            {"content": "", "tool_calls": [
                tool_call("c1", "read_file", {"path": "GOAL.md"})],
             "usage": {"prompt_tokens": "lots",
                       "completion_tokens": None}},
            {"content": "<promise>COMPLETE</promise>", "tool_calls": [],
             "usage": self.USAGE_A},
        ])
        result = run_loop(GOAL, self.workspace, sink, self.settings(),
                          chat=chat)

        self.assertEqual(result.status, "complete")
        # The malformed call contributes nothing; only USAGE_A counts
        # (completion 20, not prompt-inclusive 120).
        self.assertEqual(sink.iterations[0]["tokens"], 20)

    def test_totals_are_reset_between_iterations(self):
        sink = MemorySink()
        chat = FakeChat([
            {"content": "still working", "tool_calls": [],
             "usage": self.USAGE_A},
            {"content": "still working", "tool_calls": [],
             "usage": self.USAGE_A},
        ])
        result = run_loop(GOAL, self.workspace, sink,
                          self.settings(max_iterations=2), chat=chat)

        self.assertEqual(result.status, "failed")
        self.assertEqual(result.iterations, 2)
        # Each iteration reports its own completion sum (20), not a
        # running sum.
        self.assertEqual(sink.iterations[0]["tokens"], 20)
        self.assertEqual(sink.iterations[1]["tokens"], 20)

    def test_growing_prompt_is_not_summed(self):
        # Goal T2 regression: the prompt grows monotonically within an
        # iteration (every call re-sends the whole conversation). The
        # old arithmetic summed prompt+completion per call and inflated
        # the total by an order of magnitude; the recorded total must
        # be the completion sum only.
        sink = MemorySink()
        chat = FakeChat([
            {"content": "", "tool_calls": [
                tool_call("c1", "read_file", {"path": "GOAL.md"})],
             "usage": {"prompt_tokens": 1000, "completion_tokens": 30}},
            {"content": "", "tool_calls": [
                tool_call("c2", "read_file", {"path": "PROGRESS.md"})],
             "usage": {"prompt_tokens": 2500, "completion_tokens": 40}},
            {"content": "<promise>COMPLETE</promise>", "tool_calls": [],
             "usage": {"prompt_tokens": 4000, "completion_tokens": 50}},
        ])
        result = run_loop(GOAL, self.workspace, sink, self.settings(),
                          chat=chat)

        self.assertEqual(result.status, "complete")
        # 30 + 40 + 50 = 120 completion tokens. The old summing would
        # have reported 1350 + 2540 + 4050 = 7940.
        self.assertEqual(sink.iterations[0]["tokens"], 120)


if __name__ == "__main__":
    unittest.main()
