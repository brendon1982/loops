"""Real-behavior duplicate tests: the real `execute_tool` runs against a
temporary workspace; only `chat` is stubbed.

Subclasses provide `tool_name` and `arguments(step)`; the default
`arguments` returns identical arguments every step, so the warn/block
ladder fires. Subclasses may override it to vary the arguments.
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

# Allow running this module directly (`python tests/test_duplicate_tools.py`)
# as well as via discovery from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import ralph
from tools.test_tools_helpers import detect_test_shell
from tests.network_guard import setUpModule, tearDownModule  # noqa: F401


class ToolTypeDuplicateTests(unittest.TestCase):
    tool_name = "run_command"

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.workspace = Path(self.temp.name)
        self.log_path = self.workspace / "iter.jsonl"
        self.chat_calls = []
        self.shell, self.shell_kind = detect_test_shell()
        self.setup_workspace()

    def tearDown(self):
        self.temp.cleanup()

    def arguments(self, step):
        return {"command": "echo same"}

    def setup_workspace(self):
        """Hook for subclasses that need files in the temporary workspace."""

    def fake_chat(self, base_url, api_key, model, messages):
        self.chat_calls.append(json.loads(json.dumps(messages)))
        # The step counter is the number of tool results already in the
        # conversation, so it stays in sync even when reflection user
        # messages are appended between steps.
        step = sum(1 for m in messages if m["role"] == "tool")
        return {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": f"call_{step}",
                    "type": "function",
                    "function": {
                        "name": self.tool_name,
                        "arguments": json.dumps(self.arguments(step)),
                    },
                }
            ],
        }

    def run_iteration(self, max_steps=10):
        with mock.patch.object(ralph, "chat", side_effect=self.fake_chat):
            return ralph.run_iteration(
                iteration=1,
                max_steps=max_steps,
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

    def tool_messages(self):
        """The last tool-role message of each recorded chat request."""
        messages = []
        for request in self.chat_calls:
            tools = [m for m in request if m["role"] == "tool"]
            if tools:
                messages.append(tools[-1]["content"])
        return messages

    def logged_events(self, event):
        return [
            json.loads(line)
            for line in self.log_path.read_text(encoding="utf-8").splitlines()
            if json.loads(line)["event"] == event
        ]

    def assert_stuck_after_four(self, result):
        self.assertEqual(result.status, "stuck")
        self.assertEqual(result.stuck_count, 4)
        # Counts 1 and 2 execute; counts 3 and 4 are blocked. The blocked
        # third call triggers a reflection turn, so the fourth (stopping)
        # call arrives in the fourth chat request; its result never goes
        # back to chat because the iteration ends.
        self.assertEqual(len(self.chat_calls), 4)
        tools = self.tool_messages()
        # tools[0] and tools[1] are the executed calls; the second result
        # carries the warning, the third is blocked.
        self.assertIn("warning:", tools[1])
        self.assertIn("error: duplicate command blocked", tools[2])
        self.assertIn("intent:", tools[2])
        # The fourth call is blocked and stops the iteration; its result
        # is only in the log.
        blocked = self.logged_events("duplicate_blocked")
        self.assertEqual(len(blocked), 2)
        self.assertEqual(blocked[1]["count"], 4)
        results = [e["result"] for e in self.logged_events("tool_result")]
        self.assertIn("error: duplicate command blocked", results[-1])
        self.assertIn("iteration stopped", results[-1])
        stuck = self.logged_events("stuck")
        self.assertEqual(len(stuck), 1)
        self.assertEqual(stuck[0]["count"], 4)
        # The stuck stop is reported via the IterationResult.
        self.assertIn("stuck", result.final)

    def assert_not_stuck(self, result):
        self.assertNotEqual(result.status, "stuck")
        tools = self.tool_messages()
        for content in tools:
            self.assertNotIn("warning:", content)
            self.assertNotIn("duplicate command blocked", content)


class ReadFileDuplicateTests(ToolTypeDuplicateTests):
    tool_name = "read_file"

    def setup_workspace(self):
        (self.workspace / "notes.md").write_text(
            "line1\nline2\nline3\nline4\nline5\n", encoding="utf-8"
        )

    def arguments(self, step):
        return {"path": "notes.md", "start_line": 1, "end_line": 2}

    def test_same_range_twice_blocks(self):
        result = self.run_iteration()
        self.assert_stuck_after_four(result)
        self.assertTrue(result.stuck_key.startswith("read_file:"))
        self.assertNotEqual(result.stuck_key, "read_file")
        # The blocked result and reflection name the actual file.
        self.assertIn("notes.md", result.stuck_command)
        self.assertIn("notes.md", self.tool_messages()[2])
        reflection = [m for m in self.chat_calls[3] if m["role"] == "user"][-1]
        self.assertIn("notes.md", reflection["content"])

    def test_different_ranges_do_not_block(self):
        def arguments(step):
            return {
                "path": "notes.md",
                "start_line": step + 1,
                "end_line": step + 2,
            }

        self.arguments = arguments
        result = self.run_iteration(max_steps=4)
        self.assert_not_stuck(result)
        # Real reads: each range returned its own content. The fourth
        # tool result is only in the conversation, not in a recorded
        # request, so it is read from the log.
        self.assertIn("line1", self.tool_messages()[0])
        self.assertIn("line2", self.tool_messages()[1])
        self.assertIn("line3", self.tool_messages()[2])
        logged = [
            json.loads(line)
            for line in self.log_path.read_text(encoding="utf-8").splitlines()
        ]
        results = [e["result"] for e in logged if e["event"] == "tool_result"]
        self.assertEqual(len(results), 4)
        self.assertIn("line1", results[0])
        self.assertIn("line2", results[1])
        self.assertIn("line3", results[2])
        self.assertIn("line4", results[3])


class WriteFileDuplicateTests(ToolTypeDuplicateTests):
    tool_name = "write_file"

    def arguments(self, step):
        return {"path": "a.txt", "content": "hello", "mode": "create"}

    def test_same_content_twice_blocks(self):
        result = self.run_iteration()
        self.assert_stuck_after_four(result)
        self.assertTrue(result.stuck_key.startswith("write_file:"))
        self.assertIn("a.txt", result.stuck_command)
        self.assertIn("a.txt", self.tool_messages()[2])
        reflection = [m for m in self.chat_calls[3] if m["role"] == "user"][-1]
        self.assertIn("a.txt", reflection["content"])

    def test_equal_length_content_does_not_block(self):
        def arguments(step):
            return {
                "path": "a.txt",
                "content": "AAAA" if step == 0 else "BBBB",
                "mode": "create",
            }

        self.arguments = arguments
        result = self.run_iteration(max_steps=2)
        self.assert_not_stuck(result)
        self.assertEqual((self.workspace / "a.txt").read_text(), "BBBB")


class EditFileDuplicateTests(ToolTypeDuplicateTests):
    tool_name = "edit_file"

    def setup_workspace(self):
        (self.workspace / "app.py").write_text(
            "old0\nold1\nold2\nold3\n", encoding="utf-8"
        )

    def arguments(self, step):
        # One hunk per call. The first call really applies the hunk; the
        # second fails to find its target, so the results differ and the
        # count resets. From the third call on, the find text is gone and
        # the identical failure text fires the warn/block ladder.
        return {
            "path": "app.py",
            "edits": [{"find": "old0", "replace": "new0"}],
        }

    def test_same_edits_twice_blocks(self):
        result = self.run_iteration()
        self.assertEqual(result.status, "stuck")
        self.assertEqual(result.stuck_count, 4)
        self.assertTrue(result.stuck_key.startswith("edit_file:"))
        self.assertIn("app.py", result.stuck_command)
        # The first call really applied the hunk; the second failed to
        # find its target and changed nothing.
        self.assertEqual(
            (self.workspace / "app.py").read_text(), "new0\nold1\nold2\nold3\n"
        )
        # The blocked result and the reflection name the actual file.
        blocked = self.logged_events("duplicate_blocked")
        self.assertTrue(blocked)
        self.assertIn("app.py", blocked[0]["command"])
        reflection = [m for m in self.chat_calls if m[-1]["role"] == "user"]
        self.assertTrue(reflection)
        self.assertIn("app.py", reflection[-1][-1]["content"])
        stuck = self.logged_events("stuck")
        self.assertEqual(len(stuck), 1)
        self.assertIn("app.py", stuck[0]["command"])

    def test_different_hunks_same_count_do_not_block(self):
        def arguments(step):
            return {
                "path": "app.py",
                "edits": [{"find": f"old{step}", "replace": f"new{step}"}],
            }

        self.arguments = arguments
        result = self.run_iteration(max_steps=4)
        self.assert_not_stuck(result)
        self.assertEqual(
            (self.workspace / "app.py").read_text(), "new0\nnew1\nnew2\nnew3\n"
        )


class RunCommandDuplicateTests(ToolTypeDuplicateTests):
    tool_name = "run_command"

    def arguments(self, step):
        return {"command": "echo same"}

    def test_identical_commands_block(self):
        result = self.run_iteration()
        self.assert_stuck_after_four(result)
        self.assertEqual(result.stuck_command, "echo same")
        # `echo` is not a recognised program, so the signature falls back
        # to the normalised command prefix.
        self.assertEqual(result.stuck_key, "other:echo")
        self.assertIn("echo same", result.stuck_command)

    def test_css_appends_share_one_intent(self):
        """Run 204303 pattern: one CSS rule appended per call, text differs.

        The heredoc syntax is POSIX-only, so on Windows the real shell
        fails identically every time; the ladder then fires. What matters
        is that all calls collapse to one intent signature and the
        warning/blocked feedback names the target file.
        """
        def arguments(step):
            return {
                "command": (
                    "cat >> ralphman/static/css/components.css <<'EOF'\n"
                    f".rule{step} {{ color: red; }}\nEOF"
                )
            }

        self.arguments = arguments
        result = self.run_iteration()
        self.assert_stuck_after_four(result)
        self.assertIn("ralphman/static/css/components.css", result.stuck_command)
        keys = {
            ralph.command_key("run_command", arguments(step)) for step in range(4)
        }
        self.assertEqual(len(keys), 1)
        self.assertIn("ralphman/static/css/components.css", keys.pop())


if __name__ == "__main__":
    unittest.main()
