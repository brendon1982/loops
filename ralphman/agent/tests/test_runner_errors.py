"""Agent runner error-path tests: chat failures, bad tool calls, shell.

Mirrors the loop engine's test style (``ralphman/loop/tests/test_engine``)
with the fake chat client from ``ralphman/loop/tests/fakes.py``.

Run with:  python -m unittest ralphman.agent.tests.test_runner_errors -v
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "..", ".."))

from ralphman.agent.runner import run_agent  # noqa: E402
from ralphman.loop.sinks import MemorySink  # noqa: E402

from ralphman.loop.tests.fakes import FakeChat, tool_call  # noqa: E402

from ralphman.agent.tests.runner_test_base import (  # noqa: E402
    GOAL, INSTRUCTIONS, RunnerTestBase,
)


class TestErrorPaths(RunnerTestBase):
    def test_chat_exception_fails_with_error_event(self):
        sink = MemorySink()

        def broken_chat(messages):
            raise RuntimeError("boom")

        result = self.run_agent(broken_chat, sink)

        self.assertEqual(result.status, "failed")
        self.assertIn("RuntimeError: boom", result.error)
        error_event = sink.find("error")
        self.assertIsNotNone(error_event)
        self.assertIn("RuntimeError: boom",
                      error_event["payload"]["error"])

    def test_empty_response_fails(self):
        sink = MemorySink()
        chat = FakeChat([{"content": "", "tool_calls": []}])
        result = self.run_agent(chat, sink)

        self.assertEqual(result.status, "failed")
        self.assertIn("empty", result.error)
        self.assertIsNotNone(sink.find("empty_response"))

    def test_invalid_tool_arguments_are_reported_not_raised(self):
        # Mirrors the loop engine: a parse error becomes an error tool
        # message fed back to the model (no tool_call/tool_result event).
        sink = MemorySink()
        chat = FakeChat([
            {"content": "", "tool_calls": [
                {"id": "c1", "type": "function",
                 "function": {"name": "read_file",
                              "arguments": "{not json"}}]},
            {"content": "done", "tool_calls": []},
        ])
        result = self.run_agent(chat, sink)

        self.assertEqual(result.status, "complete")
        second_call = chat.calls[1]
        tool_messages = [m for m in second_call if m["role"] == "tool"]
        self.assertEqual(len(tool_messages), 1)
        self.assertIn("not valid JSON", tool_messages[0]["content"])

    def test_unknown_tool_is_reported_not_raised(self):
        sink = MemorySink()
        chat = FakeChat([
            {"content": "", "tool_calls": [
                tool_call("c1", "goal_list", {})]},
            {"content": "done", "tool_calls": []},
        ])
        result = self.run_agent(chat, sink)

        self.assertEqual(result.status, "complete")
        tool_result = sink.find("tool_result")
        self.assertIn("error", tool_result["payload"]["result"])

    def test_missing_shell_args_resolve_to_host_shell(self):
        # Regression (goal 23): the runner must resolve the shell triple
        # via resolve_shell even when the caller passes no shell
        # arguments (the coordinator never does). Before the fix the
        # iteration_start payload carried ``shell: null``, the system
        # prompt rendered ``Shell: None``, and every run_command tool
        # call died with ``TypeError: Value after * must be an
        # iterable, not NoneType``.
        sink = MemorySink()
        chat = FakeChat([
            {"content": "", "tool_calls": [
                tool_call("c1", "run_command",
                          {"command": "echo shell-ok"})]},
            {"content": "done", "tool_calls": []},
        ])
        result = run_agent(
            GOAL, INSTRUCTIONS, sink, self.settings(),
            workspace=self.workspace, chat=chat,
        )

        self.assertEqual(result.status, "complete")
        # iteration_start carries a real shell label, not null.
        start_event = sink.find("iteration_start")
        self.assertIsNotNone(start_event)
        self.assertIsNotNone(start_event["payload"]["shell"])
        self.assertNotEqual(start_event["payload"]["shell"], "None")
        # The system prompt never renders ``Shell: None``.
        prompt_event = sink.find("system_prompt")
        self.assertNotIn("Shell: None",
                         prompt_event["payload"]["content"])
        # The run_command tool call executed and reported a real exit
        # code (0 for ``echo shell-ok``) instead of raising.
        tool_result = sink.find("tool_result")
        self.assertIsNotNone(tool_result)
        self.assertEqual(tool_result["payload"]["name"], "run_command")
        self.assertEqual(tool_result["payload"]["exit_code"], 0)
        self.assertIn("shell-ok", tool_result["payload"]["result"])
        errors = [e for e in sink.events if e["kind"] == "error"]
        self.assertEqual(errors, [])

    def test_missing_workspace_raises_value_error(self):
        with self.assertRaises(ValueError):
            run_agent(GOAL, INSTRUCTIONS, MemorySink(), self.settings(),
                      workspace=Path(self.tmpdir) / "nope",
                      chat=FakeChat([{"content": "x", "tool_calls": []}]))


if __name__ == "__main__":
    import unittest

    unittest.main()
