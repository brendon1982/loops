"""Tests for the dedicated end-of-iteration progress phase.

The last `progress_steps` turns are reserved for updating PROGRESS.md,
and the model is told so explicitly with a user message before the phase
starts. Also covers promise handling during that phase: a COMPLETE (or
BLOCKED) promise emitted during the phase must not end the loop.
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

# Allow running this module directly (`python tests/test_progress_phase.py`)
# as well as via discovery from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import ralph
from tools.test_tools_helpers import detect_test_shell
from tests.network_guard import setUpModule, tearDownModule  # noqa: F401


class ProgressPhaseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.workspace = Path(self.temp.name)
        self.log_path = self.workspace / "iter.jsonl"
        self.chat_calls = []
        self.shell, self.shell_kind = detect_test_shell()

    def tearDown(self):
        self.temp.cleanup()

    def fake_chat(self, base_url, api_key, model, messages):
        self.chat_calls.append(json.loads(json.dumps(messages)))
        step = sum(1 for m in messages if m["role"] == "tool")
        return {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": f"call_{step}",
                    "type": "function",
                    "function": {
                        "name": "run_command",
                        "arguments": json.dumps({"command": f"echo step {step}"}),
                    },
                }
            ],
        }

    def run_iteration(self, max_steps, progress_steps):
        with mock.patch.object(ralph, "chat", side_effect=self.fake_chat):
            return ralph.run_iteration(
                iteration=1,
                max_steps=max_steps,
                progress_steps=progress_steps,
                system_prompt="system",
                workspace=self.workspace,
                log_path=self.log_path,
                base_url="http://example",
                api_key="",
                model="fake",
                shell=self.shell,
                shell_kind=self.shell_kind,
                shell_label=self.shell_kind,
                command_timeout=30,
                max_output=1000,
                verbose=False,
            )

    def logged_events(self, event):
        return [
            json.loads(line)
            for line in self.log_path.read_text(encoding="utf-8").splitlines()
            if json.loads(line)["event"] == event
        ]

    def test_progress_message_names_the_step_budget(self):
        text = ralph.progress_message(5)
        self.assertIn("5 step(s)", text)
        self.assertIn("PROGRESS.md", text)
        self.assertIn("end-of-iteration", text)

    def test_progress_phase_instruction_is_injected(self):
        result = self.run_iteration(max_steps=5, progress_steps=2)
        self.assertEqual(result.status, "step_limit")
        # 5 steps total: 3 work steps, then the phase starts at step 4.
        self.assertEqual(len(self.chat_calls), 5)
        # The instruction is a user message present from the 4th request on.
        self.assertNotIn("end-of-iteration", self.chat_calls[2][-1]["content"])
        phase_users = [
            m for m in self.chat_calls[3] if m["role"] == "user"
        ]
        self.assertTrue(phase_users[-1]["content"].startswith(
            "The working steps for this iteration are done."))
        self.assertIn("2 step(s)", phase_users[-1]["content"])
        # The instruction is logged exactly once, at the phase boundary.
        events = self.logged_events("progress_phase")
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["step"], 4)
        self.assertEqual(events[0]["progress_steps"], 2)

    def test_progress_steps_default_matches_constant(self):
        self.assertEqual(ralph.DEFAULT_PROGRESS_STEPS, 5)

    def test_progress_steps_larger_than_max_steps_still_instructs(self):
        result = self.run_iteration(max_steps=3, progress_steps=10)
        self.assertEqual(result.status, "step_limit")
        # The phase starts at step 2 (one work step minimum).
        events = self.logged_events("progress_phase")
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["step"], 2)
        phase_users = [m for m in self.chat_calls[1] if m["role"] == "user"]
        self.assertIn("10 step(s)", phase_users[-1]["content"])

    def test_progress_message_forbids_promise_markers(self):
        text = ralph.progress_message(3)
        self.assertIn("Do not output <promise>COMPLETE</promise>", text)
        self.assertIn("<promise>BLOCKED</promise>", text)


class ProgressPhasePromiseTests(unittest.TestCase):
    """A COMPLETE (or BLOCKED) promise emitted during the end-of-iteration
    progress phase must not end the loop: it is ignored and logged, and the
    iteration continues until the step limit."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.workspace = Path(self.temp.name)
        self.log_path = self.workspace / "iter.jsonl"
        self.chat_calls = []
        self.shell, self.shell_kind = detect_test_shell()

    def tearDown(self):
        self.temp.cleanup()

    def make_chat(self, promise):
        """Build a fake chat: tool calls for the work steps, then the
        promise as a plain assistant reply once the phase starts."""

        def fake_chat(base_url, api_key, model, messages):
            self.chat_calls.append(json.loads(json.dumps(messages)))
            tool_messages = sum(1 for m in messages if m["role"] == "tool")
            in_phase = any(
                m["role"] == "user"
                and "end-of-iteration" in (m.get("content") or "")
                for m in messages
            )
            if in_phase:
                return {"role": "assistant", "content": promise, "tool_calls": []}
            return {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": f"call_{tool_messages}",
                        "type": "function",
                        "function": {
                            "name": "run_command",
                            "arguments": json.dumps(
                                {"command": f"echo step {tool_messages}"}
                            ),
                        },
                    }
                ],
            }

        return fake_chat

    def run_iteration(self, max_steps, progress_steps, promise):
        with mock.patch.object(ralph, "chat", side_effect=self.make_chat(promise)):
            return ralph.run_iteration(
                iteration=1,
                max_steps=max_steps,
                progress_steps=progress_steps,
                system_prompt="system",
                workspace=self.workspace,
                log_path=self.log_path,
                base_url="http://example",
                api_key="",
                model="fake",
                shell=self.shell,
                shell_kind=self.shell_kind,
                shell_label=self.shell_kind,
                command_timeout=30,
                max_output=1000,
                verbose=False,
            )

    def logged_events(self, event):
        return [
            json.loads(line)
            for line in self.log_path.read_text(encoding="utf-8").splitlines()
            if json.loads(line)["event"] == event
        ]

    def test_complete_in_progress_phase_is_ignored(self):
        result = self.run_iteration(
            max_steps=4, progress_steps=2, promise="<promise>COMPLETE</promise>"
        )
        # The loop must not end: the iteration runs to the step limit.
        self.assertEqual(result.status, "step_limit")
        self.assertEqual(len(self.logged_events("complete")), 0)
        # The phase has 2 steps, so the promise is ignored on each of them.
        ignored = self.logged_events("complete_ignored")
        self.assertEqual([e["step"] for e in ignored], [3, 4])

    def test_blocked_in_progress_phase_is_ignored(self):
        result = self.run_iteration(
            max_steps=4, progress_steps=2, promise="<promise>BLOCKED</promise>"
        )
        self.assertEqual(result.status, "step_limit")
        self.assertEqual(len(self.logged_events("blocked")), 0)
        ignored = self.logged_events("blocked_ignored")
        self.assertEqual([e["step"] for e in ignored], [3, 4])

    def test_work_phase_complete_ends_loop(self):
        def fake_chat(base_url, api_key, model, messages):
            self.chat_calls.append(json.loads(json.dumps(messages)))
            tool_messages = sum(1 for m in messages if m["role"] == "tool")
            if tool_messages >= 1:
                return {
                    "role": "assistant",
                    "content": "done <promise>COMPLETE</promise>",
                    "tool_calls": [],
                }
            return {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_0",
                        "type": "function",
                        "function": {
                            "name": "run_command",
                            "arguments": json.dumps({"command": "echo hi"}),
                        },
                    }
                ],
            }

        with mock.patch.object(ralph, "chat", side_effect=fake_chat):
            result = ralph.run_iteration(
                iteration=1,
                max_steps=4,
                progress_steps=2,
                system_prompt="system",
                workspace=self.workspace,
                log_path=self.log_path,
                base_url="http://example",
                api_key="",
                model="fake",
                shell=self.shell,
                shell_kind=self.shell_kind,
                shell_label=self.shell_kind,
                command_timeout=30,
                max_output=1000,
                verbose=False,
            )
        self.assertEqual(result.status, "complete")
        self.assertEqual(len(self.logged_events("complete")), 1)
        self.assertEqual(len(self.logged_events("complete_ignored")), 0)


if __name__ == "__main__":
    unittest.main()
