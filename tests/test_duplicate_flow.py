"""Duplicate-command ladder tests with a fully stubbed tool layer.

Both ``ralph.chat`` and ``ralph.execute_tool`` are mocked, so these tests
focus purely on the warn/block/stuck ladder inside ``run_iteration``.
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

# Allow running this module directly (`python tests/test_duplicate_flow.py`)
# as well as via discovery from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import ralph
from tests.network_guard import setUpModule, tearDownModule  # noqa: F401


class DuplicateFlowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.workspace = Path(self.temp.name)
        self.log_path = self.workspace / "iter.jsonl"
        self.chat_calls = []
        self.run_calls = 0

    def tearDown(self):
        self.temp.cleanup()

    def fake_chat(self, base_url, api_key, model, messages):
        self.chat_calls.append(json.loads(json.dumps(messages)))
        step = len(self.chat_calls)
        return {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": f"call_{step}",
                    "type": "function",
                    "function": {
                        "name": "run_command",
                        "arguments": json.dumps({"command": "echo same"}),
                    },
                }
            ],
        }

    def fake_execute(self, name, arguments, **kwargs):
        self.run_calls += 1
        return ralph.ToolOutcome(
            result="exit_code: 0\nduration: 0.01s\noutput:\nsame",
            exit_code=0,
            duration_s=0.01,
            timed_out=False,
            command=str(arguments.get("command", "")),
            metadata={"tool": name},
        )

    def test_duplicate_escalation(self):
        with mock.patch.object(ralph, "chat", side_effect=self.fake_chat), \
                mock.patch.object(ralph, "execute_tool", side_effect=self.fake_execute):
            result = ralph.run_iteration(
                iteration=1,
                max_steps=10,
                system_prompt="system",
                workspace=self.workspace,
                base_url="http://example",
                api_key="",
                model="fake",
                shell=["bash"],
                shell_kind="posix",
                shell_label="bash",
                command_timeout=1,
                max_output=1000,
                log_path=self.log_path,
                verbose=False,
            )

        self.assertEqual(result.status, "stuck")
        self.assertEqual(result.stuck_command, "echo same")
        self.assertEqual(result.stuck_count, 4)
        self.assertNotIn("duration:", result.stuck_result)

        # Counts 1 and 2 execute; counts 3 and 4 are blocked.
        self.assertEqual(self.run_calls, 2)
        self.assertEqual(len(self.chat_calls), 4)

        third_request = self.chat_calls[2]
        third_tool = [m for m in third_request if m["role"] == "tool"][-1]
        self.assertIn("warning:", third_tool["content"])

        fourth_request = self.chat_calls[3]
        fourth_tool = [m for m in fourth_request if m["role"] == "tool"][-1]
        self.assertIn("error: duplicate command blocked", fourth_tool["content"])
        self.assertIn("was not run again", fourth_tool["content"])

        users = [m for m in fourth_request if m["role"] == "user"]
        self.assertEqual(len(users), 2)
        self.assertTrue(users[-1]["content"].startswith("You are stuck."))
        self.assertEqual(fourth_request[-1]["role"], "user")

        events = [
            json.loads(line)
            for line in self.log_path.read_text(encoding="utf-8").splitlines()
        ]
        kinds = [event["event"] for event in events]
        self.assertIn("duplicate_warning", kinds)
        self.assertIn("duplicate_blocked", kinds)
        self.assertIn("stuck", kinds)


if __name__ == "__main__":
    unittest.main()
