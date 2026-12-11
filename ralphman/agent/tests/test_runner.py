"""Agent runner tests: completion, caps, cancellation, events, errors.

Mirrors the loop engine's test style (``ralphman/loop/tests/test_engine``)
with the fake chat client from ``ralphman/loop/tests/fakes.py``.

Run with:  python -m unittest ralphman.agent.tests.test_runner -v
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import threading
from pathlib import Path
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "..", ".."))

from ralphman.agent.runner import AgentResult, run_agent  # noqa: E402
from ralphman.loop.settings import Settings  # noqa: E402
from ralphman.loop.sinks import MemorySink  # noqa: E402

from ralphman.loop.tests.fakes import FakeChat, tool_call  # noqa: E402

GOAL = "Review the change and report problems."
INSTRUCTIONS = "You are a code reviewer. Report concrete problems."


class RunnerTestBase(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-agent-runner-test-")
        self.workspace = Path(self.tmpdir)

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def settings(self, **overrides) -> Settings:
        base = dict(
            max_iterations=3,
            max_steps=6,
            interval=0.0,
        )
        base.update(overrides)
        return Settings(**base)

    def run_agent(self, chat, sink=None, **kwargs):
        return run_agent(
            GOAL, INSTRUCTIONS, sink if sink is not None else MemorySink(),
            self.settings(), workspace=self.workspace, chat=chat,
            shell=["sh", "-c"], shell_kind="posix", shell_label="sh -c",
            **kwargs,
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
    unittest.main()
