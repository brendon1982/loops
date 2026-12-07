import contextlib
import io
import json
import socket
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import ralph
from tools.test_tools import detect_test_shell


_REAL_CREATE_CONNECTION = socket.create_connection


def _blocked_create_connection(*args, **kwargs):
    raise AssertionError(
        "test attempted a real network connection; "
        "patch ralph.chat or ralph.api_request"
    )


def setUpModule():
    # A missed mock previously sent a test to http://example and hung until
    # the harness timeout. Fail fast instead of reaching the network.
    socket.create_connection = _blocked_create_connection


def tearDownModule():
    socket.create_connection = _REAL_CREATE_CONNECTION


class NetworkGuardTests(unittest.TestCase):
    def test_unpatched_chat_fails_fast(self):
        with self.assertRaises(AssertionError):
            ralph.chat(
                "http://example",
                "",
                "fake",
                [{"role": "user", "content": "x"}],
            )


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
    """Real-behavior duplicate tests: the real `execute_tool` runs against a
    temporary workspace; only `chat` is stubbed.

    Subclasses provide `tool_name` and `arguments(step)`; the default
    `arguments` returns identical arguments every step, so the warn/block
    ladder fires. Subclasses may override it to vary the arguments.
    """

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


class ProgressPhaseTests(unittest.TestCase):
    """The dedicated end-of-iteration phase: the last `progress_steps`
    turns are reserved for updating PROGRESS.md, and the model is told so
    explicitly with a user message before the phase starts."""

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
