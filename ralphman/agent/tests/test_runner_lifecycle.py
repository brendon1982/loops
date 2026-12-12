"""Agent runner lifecycle tests: completion, events, default chat path.

Mirrors the loop engine's test style (``ralphman/loop/tests/test_engine``)
with the fake chat client from ``ralphman/loop/tests/fakes.py``.

Run with:  python -m unittest ralphman.agent.tests.test_runner_lifecycle -v
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "..", ".."))

from ralphman.agent.runner import AgentResult, run_agent  # noqa: E402
from ralphman.loop.sinks import MemorySink  # noqa: E402

from ralphman.loop.tests.fakes import FakeChat, tool_call  # noqa: E402

from ralphman.agent.tests.runner_test_base import (  # noqa: E402
    GOAL, INSTRUCTIONS, RunnerTestBase,
)


class TestDefaultChat(RunnerTestBase):
    """Regression: the runner's default chat path must not raise TypeError.

    The runner's default chat callable takes only the message list
    (settings, model, and tool specs are captured by the factory); a
    previous mismatch between the default's signature and the call site
    crashed every default-path run with ``TypeError: missing 1 required
    positional argument: 'settings'``.
    """
    def test_default_chat_reaches_the_model_call(self):
        import shared.api_client as api_client

        calls: list[list[dict]] = []

        def fake_chat(base_url, api_key, model, messages, **kwargs):
            calls.append(messages)
            if len(calls) == 1:
                return {"content": "", "tool_calls": [
                    tool_call("c1", "read_file", {"path": "GOAL.md"})]}
            return {"content": "No problems found.", "tool_calls": []}

        original = api_client.chat
        api_client.chat = fake_chat
        try:
            sink = MemorySink()
            result = run_agent(
                GOAL, INSTRUCTIONS, sink, self.settings(),
                workspace=self.workspace,
                shell=["sh", "-c"], shell_kind="posix", shell_label="sh -c",
            )
        finally:
            api_client.chat = original

        self.assertEqual(result.status, "complete")
        self.assertEqual(result.final, "No problems found.")
        # The model was called once per step with the message list only.
        self.assertEqual(len(calls), 2)
        self.assertTrue(all(isinstance(m, list) for m in calls))
        # No TypeError leaked into the event stream.
        errors = [e for e in sink.events if e["kind"] == "error"]
        self.assertEqual(errors, [])


class TestCompletion(RunnerTestBase):
    def test_completes_on_text_reply_without_tool_calls(self):
        sink = MemorySink()
        chat = FakeChat([
            {"content": "", "tool_calls": [
                tool_call("c1", "read_file", {"path": "GOAL.md"})]},
            {"content": "No problems found.", "tool_calls": []},
        ])
        result = self.run_agent(chat, sink)

        self.assertIsInstance(result, AgentResult)
        self.assertEqual(result.status, "complete")
        self.assertEqual(result.iterations, 1)
        self.assertEqual(result.final, "No problems found.")
        self.assertEqual(sink.iterations[0]["status"], "complete")

    def test_system_prompt_contains_instructions_and_goal(self):
        sink = MemorySink()
        chat = FakeChat([{"content": "done", "tool_calls": []}])
        self.run_agent(chat, sink)

        prompt_event = sink.find("system_prompt")
        self.assertIsNotNone(prompt_event)
        self.assertIn(INSTRUCTIONS, prompt_event["payload"]["content"])
        self.assertIn(GOAL, prompt_event["payload"]["content"])

    def test_tool_result_is_fed_back_to_the_model(self):
        chat = FakeChat([
            {"content": "", "tool_calls": [
                tool_call("c1", "read_file", {"path": "missing.txt"})]},
            {"content": "done", "tool_calls": []},
        ])
        self.run_agent(chat)

        second_call = chat.calls[1]
        tool_messages = [m for m in second_call if m["role"] == "tool"]
        self.assertEqual(len(tool_messages), 1)
        self.assertIn("error", tool_messages[0]["content"])


class TestEventSequence(RunnerTestBase):
    def test_complete_run_emits_expected_sequence(self):
        sink = MemorySink()
        chat = FakeChat([
            {"content": "", "tool_calls": [
                tool_call("c1", "read_file", {"path": "missing.txt"})]},
            {"content": "done", "tool_calls": []},
        ])
        result = self.run_agent(chat, sink)

        self.assertEqual(result.status, "complete")
        self.assertEqual(
            sink.kinds(1),
            [
                "iteration_start",
                "system_prompt",
                "model_message",
                "tool_call",
                "tool_result",
                "model_message",
                "complete",
            ],
        )

    def test_iteration_lifecycle_is_tracked(self):
        sink = MemorySink()
        chat = FakeChat([{"content": "done", "tool_calls": []}])
        self.run_agent(chat, sink)

        self.assertEqual(len(sink.iterations), 1)
        self.assertEqual(sink.iterations[0]["number"], 1)
        self.assertEqual(sink.iterations[0]["status"], "complete")


if __name__ == "__main__":
    import unittest

    unittest.main()
