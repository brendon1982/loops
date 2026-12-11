"""The `assistant` JSONL event carries the model call's usage.

`ralph.chat` is stubbed; the tests only check the shape of the
`assistant` event written to the iteration log.
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

# Allow running this module directly (`python tests/test_usage_logging.py`)
# as well as via discovery from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import ralph
from tests.network_guard import setUpModule, tearDownModule  # noqa: F401


class UsageLoggingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.workspace = Path(self.temp.name)
        self.log_path = self.workspace / "iter.jsonl"

    def tearDown(self):
        self.temp.cleanup()

    def make_chat(self, usage):
        def fake_chat(base_url, api_key, model, messages):
            message = {
                "role": "assistant",
                "content": "<promise>COMPLETE</promise>",
                "tool_calls": [],
            }
            if usage is not None:
                message["usage"] = usage
            return message

        return fake_chat

    def run_iteration(self, fake_chat):
        with mock.patch.object(ralph, "chat", side_effect=fake_chat):
            return ralph.run_iteration(
                iteration=1,
                max_steps=1,
                system_prompt="system",
                workspace=self.workspace,
                log_path=self.log_path,
                base_url="http://example",
                api_key="",
                model="fake",
                shell=["bash"],
                shell_kind="posix",
                shell_label="posix",
                command_timeout=30,
                max_output=1000,
                verbose=False,
            )

    def assistant_events(self):
        return [
            json.loads(line)
            for line in self.log_path.read_text(encoding="utf-8").splitlines()
            if json.loads(line)["event"] == "assistant"
        ]

    def test_usage_is_logged_when_present(self):
        usage = {"prompt_tokens": 11, "completion_tokens": 7,
                 "total_tokens": 18}
        result = self.run_iteration(self.make_chat(usage))
        self.assertEqual(result.status, "complete")
        events = self.assistant_events()
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["usage"], usage)

    def test_usage_key_present_with_none_when_absent(self):
        result = self.run_iteration(self.make_chat(None))
        self.assertEqual(result.status, "complete")
        events = self.assistant_events()
        self.assertEqual(len(events), 1)
        self.assertIn("usage", events[0])
        self.assertIsNone(events[0]["usage"])
        # The rest of the event shape is unchanged.
        self.assertEqual(events[0]["content"], "<promise>COMPLETE</promise>")
        self.assertEqual(events[0]["tool_calls"], [])
        self.assertEqual(events[0]["iteration"], 1)
        self.assertEqual(events[0]["step"], 1)


if __name__ == "__main__":
    unittest.main()
