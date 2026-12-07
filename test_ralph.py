import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import ralph


class NormalizeTests(unittest.TestCase):
    def test_duration_is_ignored(self):
        raw = "exit_code: 0\r\nduration: 0.01s\r\noutput:\r\nsame"
        self.assertEqual(
            ralph.normalize_tool_result(raw),
            "exit_code: 0\noutput:\nsame",
        )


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


class ToolTypeDuplicateTests(unittest.TestCase):
    """The loop breaker keys on intent signatures for every tool type."""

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
                        "name": self.tool_name,
                        "arguments": json.dumps(self.arguments(step)),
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

    def run_iteration(self):
        with mock.patch.object(ralph, "chat", side_effect=self.fake_chat), \
                mock.patch.object(ralph, "execute_tool", side_effect=self.fake_execute):
            return ralph.run_iteration(
                iteration=1,
                max_steps=10,
                system_prompt="system",
                workspace=self.workspace,
                log_path=self.log_path,
                base_url="http://example",
                api_key="",
                model="fake",
                shell=["bash"],
                shell_kind="posix",
                shell_label="bash",
                command_timeout=1,
                max_output=1000,
                verbose=False,
            )

    def assert_stuck_after_four(self, result):
        self.assertEqual(result.status, "stuck")
        self.assertEqual(result.stuck_count, 4)
        # Counts 1 and 2 execute; counts 3 and 4 are blocked.
        self.assertEqual(self.run_calls, 2)
        self.assertEqual(len(self.chat_calls), 4)
        third_tool = [m for m in self.chat_calls[2] if m["role"] == "tool"][-1]
        self.assertIn("warning:", third_tool["content"])
        fourth_tool = [m for m in self.chat_calls[3] if m["role"] == "tool"][-1]
        self.assertIn("error: duplicate command blocked", fourth_tool["content"])
        self.assertIn("intent:", fourth_tool["content"])


class ReadFileDuplicateTests(ToolTypeDuplicateTests):
    tool_name = "read_file"

    def arguments(self, step):
        # Different line ranges: same intent (read the same file).
        return {"path": "notes.md", "start_line": step + 1, "end_line": step + 5}

    def test_varying_ranges_share_one_intent(self):
        result = self.run_iteration()
        self.assert_stuck_after_four(result)
        self.assertEqual(result.stuck_key, "read:notes.md")


class WriteFileDuplicateTests(ToolTypeDuplicateTests):
    tool_name = "write_file"

    def arguments(self, step):
        # Different content and mode: same intent (write the same file).
        return {
            "path": "style.css",
            "content": f".rule{step} {{ color: red; }}\n",
            "mode": "append" if step else "create",
        }

    def test_varying_content_shares_one_intent(self):
        result = self.run_iteration()
        self.assert_stuck_after_four(result)
        self.assertEqual(result.stuck_key, "write:style.css")


class EditFileDuplicateTests(ToolTypeDuplicateTests):
    tool_name = "edit_file"

    def arguments(self, step):
        # Different hunks: same intent (edit the same file).
        return {
            "path": "app.py",
            "edits": [{"find": f"old{step}", "replace": f"new{step}"}],
        }

    def test_varying_hunks_share_one_intent(self):
        result = self.run_iteration()
        self.assert_stuck_after_four(result)
        self.assertEqual(result.stuck_key, "edit:app.py")


class RunCommandDuplicateTests(ToolTypeDuplicateTests):
    tool_name = "run_command"

    def arguments(self, step):
        # Run 204303 pattern: one CSS rule appended per call, text differs.
        return {
            "command": (
                f"cat >> ralphman/static/css/components.css <<'EOF'\n"
                f".rule{step} {{ color: red; }}\nEOF"
            )
        }

    def test_varying_appends_share_one_intent(self):
        result = self.run_iteration()
        self.assert_stuck_after_four(result)
        self.assertIn("ralphman/static/css/components.css", result.stuck_key)


class ProgressTests(unittest.TestCase):
    def test_stuck_note_preserves_existing_content(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "PROGRESS.md"
            path.write_text("# Progress\n\nexisting\n", encoding="utf-8")
            ralph.append_stuck_note(
                path,
                2,
                "echo same",
                4,
                "exit_code: 0\nduration: 0.01s\noutput:\nsame",
            )
            text = path.read_text(encoding="utf-8")

        self.assertIn("existing", text)
        self.assertIn("## Stuck", text)
        self.assertIn("echo same", text)
        self.assertIn("exit_code: 0", text)
        self.assertNotIn("duration:", text)


class MainTests(unittest.TestCase):
    def test_repeated_stuck_exits_2(self):
        stuck = ralph.IterationResult(
            status="stuck",
            final="stuck: echo same",
            stuck_key="run_command\x00echo same",
            stuck_command="echo same",
            stuck_count=4,
            stuck_result="exit_code: 0\noutput:\nsame",
        )
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            progress = root / "PROGRESS.md"
            progress.write_text("# Progress\n\nkeep\n", encoding="utf-8")
            output = io.StringIO()
            argv = [
                "ralph.py",
                "--workspace",
                str(root),
                "--max-iterations",
                "3",
                "--interval",
                "0",
            ]
            with mock.patch.object(ralph, "resolve_model", return_value="fake"), \
                    mock.patch.object(
                        ralph, "detect_shell",
                        return_value=(["bash"], "posix", "bash"),
                    ), \
                    mock.patch.object(ralph, "run_iteration", return_value=stuck), \
                    mock.patch.object(sys, "argv", argv), \
                    contextlib.redirect_stdout(output):
                code = ralph.main()
            text = progress.read_text(encoding="utf-8")

        self.assertEqual(code, 2)
        self.assertIn("BLOCKED: repeated stuck pattern", output.getvalue())
        self.assertIn("keep", text)
        self.assertIn("## Stuck", text)
        self.assertIn("## Blocked", text)

    def test_complete_exits_0(self):
        complete = ralph.IterationResult(
            status="complete",
            final="<promise>COMPLETE</promise>",
        )
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            output = io.StringIO()
            argv = [
                "ralph.py",
                "--workspace",
                str(root),
                "--max-iterations",
                "2",
                "--interval",
                "0",
            ]
            with mock.patch.object(ralph, "resolve_model", return_value="fake"), \
                    mock.patch.object(
                        ralph, "detect_shell",
                        return_value=(["bash"], "posix", "bash"),
                    ), \
                    mock.patch.object(ralph, "run_iteration", return_value=complete), \
                    mock.patch.object(sys, "argv", argv), \
                    contextlib.redirect_stdout(output):
                code = ralph.main()

        self.assertEqual(code, 0)
        self.assertIn("goal complete", output.getvalue())


if __name__ == "__main__":
    unittest.main()
