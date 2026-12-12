"""Agent runner caps and cancellation tests.

Mirrors the loop engine's test style (``ralphman/loop/tests/test_engine``)
with the fake chat client from ``ralphman/loop/tests/fakes.py``.

Run with:  python -m unittest ralphman.agent.tests.test_runner_caps -v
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


class TestCaps(RunnerTestBase):
    def test_step_cap_exhaustion_fails(self):
        sink = MemorySink()
        # Every turn calls a tool, so the step cap is the only exit.
        chat = FakeChat([
            {"content": "", "tool_calls": [
                tool_call("c1", "read_file", {"path": "missing.txt"})]},
        ])
        result = self.run_agent(chat, sink, max_steps=2)

        self.assertEqual(result.status, "failed")
        self.assertIn("step_limit", sink.kinds(1))
        self.assertIn("max iterations", result.error)

    def test_iteration_cap_exhaustion_fails(self):
        sink = MemorySink()
        # Each iteration ends with a tool call, so the iteration cap
        # bounds the run.
        chat = FakeChat([
            {"content": "", "tool_calls": [
                tool_call("c1", "read_file", {"path": "missing.txt"})]},
        ])
        result = self.run_agent(chat, sink, max_iterations=2, max_steps=3)

        self.assertEqual(result.status, "failed")
        self.assertEqual(result.iterations, 2)
        self.assertIn("max_iterations", sink.kinds(0))

    def test_progress_steps_without_store_keeps_current_behaviour(self):
        # ``progress_steps`` only arms the phase when the run also has
        # a progress store: without one, passing it must not change the
        # run's behaviour (no phase message, no ``progress_phase``
        # event).
        sink = MemorySink()
        chat = FakeChat([{"content": "done", "tool_calls": []}])
        result = self.run_agent(chat, sink, progress_steps=3)

        self.assertEqual(result.status, "complete")
        self.assertEqual(result.iterations, 1)
        self.assertNotIn("progress_phase", sink.kinds(1))

    def test_caps_fall_back_to_settings(self):
        chat = FakeChat([
            {"content": "", "tool_calls": [
                tool_call("c1", "read_file", {"path": "missing.txt"})]},
        ])
        result = self.run_agent(chat, max_iterations=1, max_steps=1)

        self.assertEqual(result.status, "failed")
        self.assertEqual(result.iterations, 1)


class TestCancellation(RunnerTestBase):
    def test_cancel_before_start_stops(self):
        sink = MemorySink()
        cancel = threading.Event()
        cancel.set()
        chat = FakeChat([{"content": "done", "tool_calls": []}])
        result = run_agent(
            GOAL, INSTRUCTIONS, sink, self.settings(),
            cancel_event=cancel, workspace=self.workspace, chat=chat,
            shell=["sh", "-c"], shell_kind="posix", shell_label="sh -c",
        )

        self.assertEqual(result.status, "stopped")
        self.assertIn("stopped", sink.kinds(1))

    def test_cancel_during_tool_execution_stops(self):
        sink = MemorySink()
        cancel = threading.Event()
        # The tool call cancels the event via a cancel_check side effect:
        # run_command polls cancel_check, so a command that takes a
        # moment plus a pre-set event stops the run. Simplest reliable
        # path: cancel from a fake chat on the second turn.
        class CancelOnSecondTurn:
            def __init__(self):
                self.index = 0

            def __call__(self, messages):
                self.index += 1
                if self.index == 1:
                    cancel.set()
                    return {"content": "", "tool_calls": [
                        tool_call("c1", "read_file",
                                  {"path": "missing.txt"})]}
                return {"content": "done", "tool_calls": []}

        result = run_agent(
            GOAL, INSTRUCTIONS, sink, self.settings(),
            cancel_event=cancel, workspace=self.workspace,
            chat=CancelOnSecondTurn(),
            shell=["sh", "-c"], shell_kind="posix", shell_label="sh -c",
        )

        self.assertEqual(result.status, "stopped")
        self.assertEqual(sink.iterations[0]["status"], "stopped")


if __name__ == "__main__":
    import unittest

    unittest.main()
