"""Agent runner per-iteration step accounting.

The runner shares the loop engine's sink contract: ``iteration_finish``
receives the steps taken *in that iteration*, not a run-wide running
total. ``AgentResult.steps`` stays the run-wide total (the pipeline
step row reports one step count for the whole agent run).

Run with:  python -m unittest ralphman.agent.tests.test_runner_iteration_steps -v
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "..", ".."))

from ralphman.loop.progress_store import ProgressStore  # noqa: E402
from ralphman.loop.sinks import MemorySink  # noqa: E402

from ralphman.loop.tests.fakes import FakeChat, tool_call  # noqa: E402

from ralphman.agent.tests.runner_test_base import RunnerTestBase  # noqa: E402


def _work_turn(call_id: str) -> dict:
    """One working step: a tool call that never completes the run."""
    return {"content": "", "tool_calls": [
        tool_call(call_id, "read_file", {"path": "missing.txt"})]}


class TestPerIterationStepCount(RunnerTestBase):
    def setUp(self):
        super().setUp()
        self.progress_store = ProgressStore(
            os.path.join(self.tmpdir, "progress.db"))

    def test_steps_are_per_iteration_not_cumulative(self):
        # max_steps=3, progress_steps=1 -> work_steps=2. Iteration 1
        # spends 2 working steps and then runs out of steps inside the
        # progress phase (3 steps total); iteration 2 completes on its
        # first step. The recorded counts must be 3 and 1 — a cumulative
        # counter would record 3 and 4.
        sink = MemorySink()
        chat = FakeChat([
            _work_turn("c1"),
            _work_turn("c2"),
            _work_turn("c3"),
            {"content": "done", "tool_calls": []},
        ])
        result = self.run_agent(chat, sink, progress_steps=1,
                                max_steps=3, max_iterations=2,
                                progress_store=self.progress_store)

        self.assertEqual(result.status, "complete")
        self.assertEqual(result.iterations, 2)
        recorded = {row["number"]: row["steps"] for row in sink.iterations}
        self.assertEqual(recorded, {1: 3, 2: 1})
        # The run-wide total is still reported on the result.
        self.assertEqual(result.steps, 4)

    def test_recorded_count_matches_that_iterations_event_steps(self):
        # The events table restarts ``step`` at 1 every iteration, so the
        # highest step number seen in an iteration is that iteration's
        # step count; the recorded count must agree with it.
        sink = MemorySink()
        chat = FakeChat([
            _work_turn("c1"),
            _work_turn("c2"),
            _work_turn("c3"),
            _work_turn("c4"),
            {"content": "done", "tool_calls": []},
        ])
        result = self.run_agent(chat, sink, progress_steps=1,
                                max_steps=4, max_iterations=2,
                                progress_store=self.progress_store)

        self.assertEqual(result.status, "complete")
        self.assertEqual(result.iterations, 2)
        for row in sink.iterations:
            number = row["number"]
            highest = max(e["step"] for e in sink.events
                          if e["iteration"] == number and e["step"])
            self.assertEqual(row["steps"], highest)
        self.assertEqual(sum(row["steps"] for row in sink.iterations),
                         result.steps)


if __name__ == "__main__":
    unittest.main()
