"""Per-iteration step accounting: ``iterations.steps`` is the count of
steps taken *in that iteration*, not a run-wide running total.

The events table numbers ``step`` per iteration (it restarts at 1 for
every iteration) and the goal dialog renders one step count per
iteration row, so the recorded count must be per-iteration too. A
cumulative value made iteration 2+ display the sum of all prior
iterations' steps.

Run with:  python -m unittest ralphman.loop.tests.test_engine_iteration_steps -v
"""

from __future__ import annotations

import sys
import unittest

from ralphman.loop.engine import run_loop  # noqa: E402
from ralphman.loop.sinks import MemorySink  # noqa: E402

from ralphman.loop.tests.engine_test_base import GOAL, EngineTestBase  # noqa: E402
from ralphman.loop.tests.fakes import FakeChat, tool_call  # noqa: E402


def _work_turn(call_id: str, line: int) -> dict:
    """One working step: a read of a distinct line (never a duplicate)."""
    return {"content": "", "tool_calls": [
        tool_call(call_id, "read_file",
                  {"path": "GOAL.md", "start_line": line,
                   "end_line": line})]}


class TestPerIterationStepCount(EngineTestBase):
    def test_steps_are_per_iteration_not_cumulative(self):
        # max_steps=3, progress_steps=1 -> work_steps=2. Iteration 1
        # spends 2 working steps and then runs out of steps inside the
        # progress phase (3 steps total); iteration 2 completes on its
        # first step. The recorded counts must be 3 and 1 — a cumulative
        # counter would record 3 and 4.
        sink = MemorySink()
        chat = FakeChat([
            _work_turn("c1", 1),
            _work_turn("c2", 2),
            _work_turn("c3", 3),
            {"content": "<promise>COMPLETE</promise>", "tool_calls": []},
        ])
        result = run_loop(GOAL, self.workspace, sink,
                          self.settings(max_iterations=2, max_steps=3,
                                        progress_steps=1),
                          chat=chat)

        self.assertEqual(result.status, "complete")
        self.assertEqual(result.iterations, 2)
        recorded = {row["number"]: row["steps"] for row in sink.iterations}
        self.assertEqual(recorded, {1: 3, 2: 1})

    def test_recorded_count_matches_that_iterations_event_steps(self):
        # The events table restarts ``step`` at 1 every iteration, so the
        # highest step number seen in an iteration is that iteration's
        # step count. The recorded count must agree with it.
        sink = MemorySink()
        chat = FakeChat([
            _work_turn("c1", 1),
            _work_turn("c2", 2),
            _work_turn("c3", 3),
            _work_turn("c4", 4),
            {"content": "<promise>COMPLETE</promise>", "tool_calls": []},
        ])
        result = run_loop(GOAL, self.workspace, sink,
                          self.settings(max_iterations=2, max_steps=4,
                                        progress_steps=1),
                          chat=chat)

        self.assertEqual(result.status, "complete")
        self.assertEqual(result.iterations, 2)
        for row in sink.iterations:
            number = row["number"]
            highest = max(e["step"] for e in sink.events
                          if e["iteration"] == number and e["step"])
            self.assertEqual(row["steps"], highest)
        # And the two iterations' counts sum to the run's step total.
        self.assertEqual(sum(row["steps"] for row in sink.iterations),
                         len([e for e in sink.events
                              if e["kind"] == "model_message"]))

    def test_step_limit_still_enforced_per_iteration(self):
        # The step cap is per iteration (the loop variable restarts each
        # iteration), so resetting the counter must not change when a
        # run ends on ``step_limit``.
        sink = MemorySink()
        chat = FakeChat([_work_turn("c1", 1)] * 8)
        result = run_loop(GOAL, self.workspace, sink,
                          self.settings(max_iterations=2, max_steps=2,
                                        progress_steps=1),
                          chat=chat)

        self.assertEqual(result.status, "failed")
        self.assertIn("step_limit", sink.kinds(1))
        self.assertIn("step_limit", sink.kinds(2))
        recorded = {row["number"]: row["steps"] for row in sink.iterations}
        self.assertEqual(recorded, {1: 2, 2: 2})


if __name__ == "__main__":
    unittest.main()
