"""Engine tests: event sequence, cancellation, and result statuses.

Run with:  python -m unittest ralphman.loop.tests.test_engine -v
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import threading
from pathlib import Path
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "..", ".."))

from ralphman.loop.engine import LoopResult, run_loop  # noqa: E402
from ralphman.loop.settings import Settings  # noqa: E402
from ralphman.loop.sinks import MemorySink  # noqa: E402

from ralphman.loop.tests.fakes import FakeChat, tool_call  # noqa: E402

GOAL = "Goal: do the thing."


class EngineTestBase(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-loop-engine-test-")
        self.workspace = Path(self.tmpdir)
        (self.workspace / "GOAL.md").write_text(GOAL, encoding="utf-8")
        (self.workspace / "PROGRESS.md").write_text(
            "(PROGRESS.md is missing or empty)\n", encoding="utf-8"
        )

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def settings(self, **overrides) -> Settings:
        base = dict(
            max_iterations=3,
            max_steps=6,
            progress_steps=2,
            interval=0.0,
        )
        base.update(overrides)
        return Settings(**base)


class TestEventSequence(EngineTestBase):
    def test_complete_run_emits_expected_sequence(self):
        sink = MemorySink()
        chat = FakeChat([
            {"content": "", "tool_calls": [
                tool_call("c1", "read_file", {"path": "GOAL.md"})]},
            {"content": "<promise>COMPLETE</promise>", "tool_calls": []},
        ])
        result = run_loop(GOAL, self.workspace, sink, self.settings(),
                          chat=chat)

        self.assertEqual(result.status, "complete")
        self.assertEqual(result.iterations, 1)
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
        # The iteration row is tracked and finished with the right status.
        self.assertEqual(len(sink.iterations), 1)
        self.assertEqual(sink.iterations[0]["number"], 1)
        self.assertEqual(sink.iterations[0]["status"], "complete")
        self.assertIsNotNone(sink.iterations[0]["started"])
        self.assertIsNotNone(sink.iterations[0]["finished"])

        # The system prompt embeds the goal override.
        prompt_event = sink.find("system_prompt", 1)
        self.assertIn(GOAL, prompt_event["payload"]["content"])

        # The tool result carries the file content.
        tool_result = sink.find("tool_result", 1)
        self.assertEqual(tool_result["payload"]["name"], "read_file")
        self.assertIn("Goal: do the thing.",
                      tool_result["payload"]["result"])

    def test_blocked_run_returns_failed(self):
        sink = MemorySink()
        chat = FakeChat([
            {"content": "",
             "tool_calls": [tool_call("c1", "read_file",
                                      {"path": "GOAL.md"})]},
            {"content": "<promise>BLOCKED</promise>", "tool_calls": []},
        ])
        result = run_loop(GOAL, self.workspace, sink, self.settings(),
                          chat=chat)
        self.assertEqual(result.status, "failed")
        self.assertIn("blocked", result.error)
        self.assertIn("blocked", sink.kinds(1))

    def test_max_iterations_returns_failed(self):
        sink = MemorySink()
        chat = FakeChat([{"content": "still working", "tool_calls": []}])
        result = run_loop(GOAL, self.workspace, sink,
                          self.settings(max_iterations=2), chat=chat)
        self.assertEqual(result.status, "failed")
        self.assertIn("max iterations", result.error)
        self.assertEqual(result.iterations, 2)
        self.assertEqual(len(sink.iterations), 2)
        self.assertIsNotNone(sink.find("max_iterations"))

    def test_progress_phase_events(self):
        sink = MemorySink()
        # 6 steps: work_steps = 6 - 2 = 4, so the progress phase starts
        # at step 5. The model alternates read_file calls (distinct line
        # ranges, so the duplicate ladder never fires); the loop ends on
        # step_limit after the progress phase.
        chat = FakeChat([
            {"content": "",
             "tool_calls": [tool_call("c1", "read_file",
                                      {"path": "GOAL.md",
                                       "start_line": 1,
                                       "end_line": 1})]},
            {"content": "",
             "tool_calls": [tool_call("c2", "read_file",
                                      {"path": "GOAL.md",
                                       "start_line": 2,
                                       "end_line": 2})]},
            {"content": "",
             "tool_calls": [tool_call("c3", "read_file",
                                      {"path": "GOAL.md",
                                       "start_line": 3,
                                       "end_line": 3})]},
            {"content": "",
             "tool_calls": [tool_call("c4", "read_file",
                                      {"path": "GOAL.md",
                                       "start_line": 4,
                                       "end_line": 4})]},
            {"content": "",
             "tool_calls": [tool_call("c5", "read_file",
                                      {"path": "GOAL.md",
                                       "start_line": 5,
                                       "end_line": 5})]},
            {"content": "",
             "tool_calls": [tool_call("c6", "read_file",
                                      {"path": "GOAL.md",
                                       "start_line": 6,
                                       "end_line": 6})]},
        ])
        result = run_loop(GOAL, self.workspace, sink, self.settings(),
                          chat=chat)
        self.assertEqual(result.status, "failed")  # step_limit per iteration
        self.assertIn("progress_phase", sink.kinds(1))
        self.assertIn("step_limit", sink.kinds(1))

    def test_duplicate_ladder_warns_and_blocks(self):
        sink = MemorySink()
        # Same read_file call repeatedly: warn at 2, block at 3, stop at 4.
        chat = FakeChat([
            {"content": "", "tool_calls": [
                tool_call("c1", "read_file", {"path": "GOAL.md"})]},
        ] * 6)
        result = run_loop(GOAL, self.workspace, sink, self.settings(),
                          chat=chat)
        self.assertEqual(result.status, "failed")
        self.assertIn("duplicate_warning", sink.kinds(1))
        self.assertIn("duplicate_blocked", sink.kinds(1))
        self.assertIn("stuck", sink.kinds(1))
        # A stuck note was appended to PROGRESS.md.
        progress = (self.workspace / "PROGRESS.md").read_text(encoding="utf-8")
        self.assertIn("## Stuck", progress)

    def test_error_in_chat_returns_failed(self):
        sink = MemorySink()

        def boom(messages):
            raise RuntimeError("model exploded")

        result = run_loop(GOAL, self.workspace, sink, self.settings(),
                          chat=boom)
        self.assertEqual(result.status, "failed")
        self.assertIn("model exploded", result.error)
        error_event = sink.find("error")
        self.assertIsNotNone(error_event)
        self.assertIn("model exploded", error_event["payload"]["error"])


class TestTruncatedToolCall(EngineTestBase):
    """A tool call written as XML text and cut off mid-tag must not end
    the iteration with ``no_action``; the model gets a nudge to retry."""

    TRUNCATED = (
        '<tool_call>\n<function=write_file>\n<parameter=path>\n'
        'big_test.py\n</parameter >\n<parameter=content>\n'
        'x = 1\nself.assertEqual(body'
    )

    def test_truncated_tool_call_is_retried(self):
        sink = MemorySink()
        chat = FakeChat([
            {"content": self.TRUNCATED, "tool_calls": []},
            {"content": "", "tool_calls": [
                tool_call("c1", "read_file", {"path": "GOAL.md"})]},
            {"content": "<promise>COMPLETE</promise>", "tool_calls": []},
        ])
        result = run_loop(GOAL, self.workspace, sink, self.settings(),
                          chat=chat)
        self.assertEqual(result.status, "complete")
        self.assertIsNotNone(sink.find("truncated_tool_call", 1))
        # The nudge must reach the model on the retry turn: the second
        # call's message list contains the truncated assistant message
        # followed by the user nudge.
        retry_messages = chat.calls[1]
        nudges = [m for m in retry_messages
                  if m["role"] == "user" and "token" in m["content"]]
        self.assertEqual(len(nudges), 1)
        # The truncated turn is kept in the conversation as the assistant
        # message immediately before the nudge.
        nudge_index = retry_messages.index(nudges[0])
        self.assertEqual(retry_messages[nudge_index - 1]["role"], "assistant")
        self.assertEqual(retry_messages[nudge_index - 1]["content"],
                         self.TRUNCATED)

    def test_truncated_tool_call_gives_up_after_limit(self):
        sink = MemorySink()
        chat = FakeChat([{"content": self.TRUNCATED, "tool_calls": []}])
        result = run_loop(GOAL, self.workspace, sink,
                          self.settings(max_steps=8), chat=chat)
        # The iteration ends with no_action, but only after the retries
        # are exhausted (1 initial + 2 retries = 3 truncated turns).
        self.assertEqual(result.status, "failed")  # max iterations hit
        retries = [e for e in sink.events
                   if e["kind"] == "truncated_tool_call"
                   and e["iteration"] == 1]
        self.assertEqual(len(retries), 2)
        self.assertIsNotNone(sink.find("truncated_tool_call_gave_up", 1))

    def test_complete_xml_tool_call_is_not_treated_as_truncated(self):
        # A closed XML block is ordinary content, not a truncation.
        sink = MemorySink()
        chat = FakeChat([
            {"content": "<tool_call>\n<function=write_file>\n</tool_call>",
             "tool_calls": []},
        ])
        result = run_loop(GOAL, self.workspace, sink, self.settings(),
                          chat=chat)
        self.assertIsNone(sink.find("truncated_tool_call", 1))
        self.assertIsNotNone(sink.find("no_action", 1))


class TestCancellation(EngineTestBase):
    def test_cancel_between_steps_stops_loop(self):
        sink = MemorySink()
        cancel = threading.Event()

        def chat(messages):
            cancel.set()
            return {"content": "working", "tool_calls": []}

        result = run_loop(GOAL, self.workspace, sink,
                          self.settings(max_iterations=5), cancel,
                          chat=chat)
        self.assertEqual(result.status, "stopped")
        self.assertIsNotNone(sink.find("stopped"))

    def test_cancel_during_tool_kills_subprocess(self):
        sink = MemorySink()
        cancel = threading.Event()
        marker = os.path.join(self.tmpdir, "sleep-done")

        turns = {"n": 0}

        def chat(messages):
            turns["n"] += 1
            # First turn: a long-running command; cancel it shortly after.
            if turns["n"] == 1:
                threading.Timer(0.5, cancel.set).start()
                return {"content": "", "tool_calls": [
                    tool_call("c1", "run_command",
                              {"command": f"sleep 30 && touch '{marker}'"})]}
            return {"content": "done", "tool_calls": []}

        started = time.monotonic()
        result = run_loop(GOAL, self.workspace, sink,
                          self.settings(max_iterations=2), cancel,
                          chat=chat)
        elapsed = time.monotonic() - started

        self.assertEqual(result.status, "stopped")
        # The loop must return promptly after the cancel, not after the
        # full 30s sleep.
        self.assertLess(elapsed, 10)
        self.assertFalse(os.path.exists(marker))
        self.assertIsNotNone(sink.find("stopped"))


class TestBoardPathPlumbing(EngineTestBase):
    """The engine must forward ``settings.board_path`` to execute_tool."""

    def test_board_path_flows_into_execute_tool(self):
        # ``run_loop`` calls the ``execute_tool`` name bound in
        # ``ralphman.loop.engine`` (``from tools.loop_registry import
        # execute_tool``), so the spy must replace that module attribute,
        # not the one on ``tools.loop_registry``.
        import ralphman.loop.engine as engine_module

        captured: dict = {}
        real_execute = engine_module.execute_tool

        def spy(name, arguments, **kwargs):
            captured.update(kwargs)
            return real_execute(name, arguments, **kwargs)

        engine_module.execute_tool = spy
        try:
            sink = MemorySink()
            chat = FakeChat([
                {"content": "", "tool_calls": [
                    tool_call("c1", "read_file", {"path": "GOAL.md"})]},
                {"content": "<promise>COMPLETE</promise>", "tool_calls": []},
            ])
            board = str(self.workspace / "custom" / "board.db")
            result = run_loop(GOAL, self.workspace, sink,
                              self.settings(board_path=board), chat=chat)
        finally:
            engine_module.execute_tool = real_execute

        self.assertEqual(result.status, "complete")
        self.assertEqual(captured.get("board_path"), board)

    def test_board_path_defaults_to_none(self):
        self.assertIsNone(Settings().board_path)


class TestInstructions(EngineTestBase):
    """``run_loop(instructions=...)`` drives the emitted system prompt."""

    def test_instructions_appear_in_system_prompt_event(self):
        sink = MemorySink()
        chat = FakeChat([
            {"content": "<promise>COMPLETE</promise>", "tool_calls": []},
        ])
        result = run_loop(GOAL, self.workspace, sink, self.settings(),
                          chat=chat,
                          instructions="CUSTOM LOOP INSTRUCTIONS MARKER")
        self.assertEqual(result.status, "complete")
        prompt_event = sink.find("system_prompt", 1)
        self.assertIn("CUSTOM LOOP INSTRUCTIONS MARKER",
                      prompt_event["payload"]["content"])

    def test_empty_instructions_fall_back_to_default_prompt(self):
        from shared.prompts import DEFAULT_PROMPT

        sink = MemorySink()
        chat = FakeChat([
            {"content": "<promise>COMPLETE</promise>", "tool_calls": []},
        ])
        run_loop(GOAL, self.workspace, sink, self.settings(),
                 chat=chat, instructions="   ")
        prompt_event = sink.find("system_prompt", 1)
        self.assertIn(DEFAULT_PROMPT.strip()[:80],
                      prompt_event["payload"]["content"])

    def test_no_prompt_md_read_on_v2_path(self):
        # The v2 path must not read PROMPT.md from the workspace: with a
        # sentinel file present, the emitted prompt must not contain it.
        (self.workspace / "PROMPT.md").write_text(
            "SENTINEL PROMPT FILE CONTENT",
            encoding="utf-8",
        )
        sink = MemorySink()
        chat = FakeChat([
            {"content": "<promise>COMPLETE</promise>", "tool_calls": []},
        ])
        run_loop(GOAL, self.workspace, sink, self.settings(),
                 chat=chat, instructions="ONLY THESE INSTRUCTIONS")
        prompt_event = sink.find("system_prompt", 1)
        self.assertNotIn("SENTINEL PROMPT FILE CONTENT",
                         prompt_event["payload"]["content"])


class TestProgressStorePath(EngineTestBase):
    """With a ``ProgressStore``, the progress record lives in the goal DB.

    The system prompt's progress section comes from the store, the
    ``progress_update`` tool writes to the store, stuck/blocked notes
    land in the store, and ``PROGRESS.md`` is never read or written.
    """

    def setUp(self):
        super().setUp()
        from ralphman.loop.progress_store import ProgressStore

        self.goal_db = os.path.join(self.tmpdir, "goal.db")
        self.progress_store = ProgressStore(self.goal_db)

    def test_system_prompt_progress_section_comes_from_store(self):
        self.progress_store.append("## Iteration 0\n\nSTORE SENTINEL TEXT")
        sink = MemorySink()
        chat = FakeChat([
            {"content": "<promise>COMPLETE</promise>", "tool_calls": []},
        ])
        run_loop(GOAL, self.workspace, sink, self.settings(),
                 chat=chat, progress_store=self.progress_store)
        prompt_event = sink.find("system_prompt", 1)
        self.assertIn("STORE SENTINEL TEXT",
                      prompt_event["payload"]["content"])
        # The file fallback is not used: the sentinel PROGRESS.md text
        # written in setUp must not appear.
        self.assertNotIn("(PROGRESS.md is missing or empty)",
                         prompt_event["payload"]["content"])

    def test_configured_progress_limit_truncates_with_recovery_marker(self):
        # A record over the configured ``progress_limit`` reaches the
        # model as head+tail with the actionable recovery marker.
        self.progress_store.replace("x" * 5000)
        sink = MemorySink()
        chat = FakeChat([
            {"content": "<promise>COMPLETE</promise>", "tool_calls": []},
        ])
        run_loop(GOAL, self.workspace, sink,
                 self.settings(progress_limit=2000),
                 chat=chat, progress_store=self.progress_store)
        prompt_event = sink.find("system_prompt", 1)
        content = prompt_event["payload"]["content"]
        self.assertIn("characters omitted", content)
        self.assertIn('progress_update mode "read"', content)
        # The full record is not in the prompt (it was truncated).
        self.assertNotIn("x" * 5000, content)
        # The raw record in the store is untouched.
        self.assertEqual(len(self.progress_store.read()), 5000)

    def test_progress_update_tool_writes_to_store(self):
        sink = MemorySink()
        chat = FakeChat([
            {"content": "", "tool_calls": [
                tool_call("c1", "progress_update",
                          {"content": "## Iteration 1\n\nDid the thing."})]},
            {"content": "<promise>COMPLETE</promise>", "tool_calls": []},
        ])
        result = run_loop(GOAL, self.workspace, sink, self.settings(),
                          chat=chat, progress_store=self.progress_store)
        self.assertEqual(result.status, "complete")
        tool_result = sink.find("tool_result", 1)
        self.assertEqual(tool_result["payload"]["name"], "progress_update")
        self.assertIn("progress appended", tool_result["payload"]["result"])
        self.assertIn("Did the thing.", self.progress_store.read())

    def test_stuck_note_lands_in_store_not_on_disk(self):
        # PROGRESS.md is deleted so any file-based write would fail.
        (self.workspace / "PROGRESS.md").unlink()
        sink = MemorySink()
        chat = FakeChat([
            {"content": "", "tool_calls": [
                tool_call("c1", "read_file", {"path": "GOAL.md"})]},
        ] * 6)
        result = run_loop(GOAL, self.workspace, sink, self.settings(),
                          chat=chat, progress_store=self.progress_store)
        self.assertEqual(result.status, "failed")
        self.assertIn("stuck", sink.kinds(1))
        record = self.progress_store.read()
        self.assertIn("## Stuck", record)
        self.assertFalse((self.workspace / "PROGRESS.md").exists())

    def test_blocked_note_lands_in_store(self):
        (self.workspace / "PROGRESS.md").unlink()
        sink = MemorySink()
        chat = FakeChat([
            {"content": "", "tool_calls": [
                tool_call("c1", "read_file", {"path": "GOAL.md"})]},
        ] * 12)
        result = run_loop(GOAL, self.workspace, sink,
                          self.settings(max_iterations=3),
                          chat=chat, progress_store=self.progress_store)
        self.assertEqual(result.status, "failed")
        record = self.progress_store.read()
        self.assertIn("## Stuck", record)
        self.assertIn("## Blocked", record)
        self.assertFalse((self.workspace / "PROGRESS.md").exists())

    def test_no_progress_md_written_on_store_path(self):
        # A sentinel PROGRESS.md must survive the run untouched: the
        # store path never writes the file.
        sentinel = "SENTINEL PROGRESS FILE CONTENT\n"
        (self.workspace / "PROGRESS.md").write_text(sentinel,
                                                    encoding="utf-8")
        sink = MemorySink()
        chat = FakeChat([
            {"content": "", "tool_calls": [
                tool_call("c1", "progress_update",
                          {"content": "iteration note"})]},
            {"content": "<promise>COMPLETE</promise>", "tool_calls": []},
        ])
        run_loop(GOAL, self.workspace, sink, self.settings(),
                 chat=chat, progress_store=self.progress_store)
        self.assertEqual(
            (self.workspace / "PROGRESS.md").read_text(encoding="utf-8"),
            sentinel)

    def test_progress_phase_event_sequence_preserved_with_store(self):
        sink = MemorySink()
        # 6 steps: work_steps = 4, so progress_phase fires at step 5.
        chat = FakeChat([
            {"content": "", "tool_calls": [
                tool_call("c1", "read_file",
                          {"path": "GOAL.md", "start_line": 1,
                           "end_line": 1})]},
            {"content": "", "tool_calls": [
                tool_call("c2", "read_file",
                          {"path": "GOAL.md", "start_line": 2,
                           "end_line": 2})]},
            {"content": "", "tool_calls": [
                tool_call("c3", "read_file",
                          {"path": "GOAL.md", "start_line": 3,
                           "end_line": 3})]},
            {"content": "", "tool_calls": [
                tool_call("c4", "read_file",
                          {"path": "GOAL.md", "start_line": 4,
                           "end_line": 4})]},
            {"content": "", "tool_calls": [
                tool_call("c5", "progress_update",
                          {"content": "phase note"})]},
            {"content": "", "tool_calls": [
                tool_call("c6", "read_file",
                          {"path": "GOAL.md", "start_line": 6,
                           "end_line": 6})]},
        ])
        result = run_loop(GOAL, self.workspace, sink, self.settings(),
                          chat=chat, progress_store=self.progress_store)
        self.assertEqual(result.status, "failed")  # step_limit
        kinds = sink.kinds(1)
        self.assertIn("progress_phase", kinds)
        # progress_phase is emitted at step work_steps + 1 = 5.
        phase_event = sink.find("progress_phase", 1)
        self.assertEqual(phase_event["step"], 5)
        # The progress_update in the phase wrote to the store.
        self.assertIn("phase note", self.progress_store.read())

    def test_markers_ignored_during_progress_phase_with_store(self):
        sink = MemorySink()
        chat = FakeChat([
            {"content": "", "tool_calls": [
                tool_call("c1", "read_file",
                          {"path": "GOAL.md", "start_line": 1,
                           "end_line": 1})]},
            {"content": "", "tool_calls": [
                tool_call("c2", "read_file",
                          {"path": "GOAL.md", "start_line": 2,
                           "end_line": 2})]},
            {"content": "", "tool_calls": [
                tool_call("c3", "read_file",
                          {"path": "GOAL.md", "start_line": 3,
                           "end_line": 3})]},
            {"content": "", "tool_calls": [
                tool_call("c4", "read_file",
                          {"path": "GOAL.md", "start_line": 4,
                           "end_line": 4})]},
            {"content": "<promise>COMPLETE</promise>", "tool_calls": []},
            {"content": "<promise>BLOCKED</promise>", "tool_calls": []},
        ])
        result = run_loop(GOAL, self.workspace, sink, self.settings(),
                          chat=chat, progress_store=self.progress_store)
        self.assertEqual(result.status, "failed")  # step_limit
        kinds = sink.kinds(1)
        self.assertIn("complete_ignored", kinds)
        self.assertIn("blocked_ignored", kinds)
        self.assertNotIn("complete", kinds)

    def test_file_fallback_without_store_still_works(self):
        # Without a store, the file-based PROGRESS.md path is kept.
        sink = MemorySink()
        chat = FakeChat([
            {"content": "", "tool_calls": [
                tool_call("c1", "read_file", {"path": "GOAL.md"})]},
        ] * 6)
        result = run_loop(GOAL, self.workspace, sink, self.settings(),
                          chat=chat)
        self.assertEqual(result.status, "failed")
        progress = (self.workspace / "PROGRESS.md").read_text(
            encoding="utf-8")
        self.assertIn("## Stuck", progress)


class TestDefaultChat(EngineTestBase):
    """Regression: the default chat path must not raise TypeError.

    The engine's default chat callable takes only the message list
    (settings are captured by the factory); a previous mismatch between
    the default's signature and the call site crashed every
    scheduler-run goal with ``TypeError: missing 1 required positional
    argument: 'settings'``.
    """
    def test_default_chat_reaches_the_model_call(self):
        import ralphman.loop.api as loop_api

        calls: list[list[dict]] = []

        def fake_api_chat(base_url, api_key, model, messages, **kwargs):
            calls.append(messages)
            if len(calls) == 1:
                return {"content": "", "tool_calls": [
                    tool_call("c1", "read_file", {"path": "GOAL.md"})]}
            return {"content": "<promise>COMPLETE</promise>",
                    "tool_calls": []}

        original = loop_api.chat
        loop_api.chat = fake_api_chat
        try:
            sink = MemorySink()
            result = run_loop(GOAL, self.workspace, sink, self.settings())
        finally:
            loop_api.chat = original

        self.assertEqual(result.status, "complete")
        self.assertEqual(result.error, "")
        # The model was called once per step with the message list only.
        self.assertEqual(len(calls), 2)
        self.assertTrue(all(isinstance(m, list) for m in calls))
        # No TypeError leaked into the event stream.
        errors = [e for e in sink.events if e["kind"] == "error"]
        self.assertEqual(errors, [])


class TestUsageInModelMessage(EngineTestBase):
    """The ``model_message`` payload carries the chat's usage (or None)."""

    USAGE = {"prompt_tokens": 11, "completion_tokens": 7,
             "total_tokens": 18}

    def test_usage_is_carried_when_present(self):
        sink = MemorySink()
        chat = FakeChat([
            {"content": "<promise>COMPLETE</promise>", "tool_calls": [],
             "usage": self.USAGE},
        ])
        result = run_loop(GOAL, self.workspace, sink, self.settings(),
                          chat=chat)

        self.assertEqual(result.status, "complete")
        event = sink.find("model_message", 1)
        self.assertEqual(event["payload"]["usage"], self.USAGE)

    def test_usage_is_none_when_absent(self):
        sink = MemorySink()
        chat = FakeChat([
            {"content": "<promise>COMPLETE</promise>", "tool_calls": []},
        ])
        result = run_loop(GOAL, self.workspace, sink, self.settings(),
                          chat=chat)

        self.assertEqual(result.status, "complete")
        event = sink.find("model_message", 1)
        # The key is present with value None (api_client contract).
        self.assertIn("usage", event["payload"])
        self.assertIsNone(event["payload"]["usage"])
        # Nothing else changed.
        self.assertEqual(event["payload"]["content"],
                         "<promise>COMPLETE</promise>")
        self.assertEqual(event["payload"]["tool_calls"], [])


class TestIterationTokenTotals(EngineTestBase):
    """``iteration_finish`` receives the iteration's summed completion
    tokens (goal T2 — completion-only; prompt tokens are the running
    context, re-sent on every call, and are never summed)."""

    USAGE_A = {"prompt_tokens": 100, "completion_tokens": 20,
               "total_tokens": 120}
    USAGE_B = {"prompt_tokens": 300, "completion_tokens": 50,
               "total_tokens": 350}

    def test_total_is_passed_to_iteration_finish(self):
        sink = MemorySink()
        chat = FakeChat([
            {"content": "<promise>COMPLETE</promise>", "tool_calls": [],
             "usage": self.USAGE_A},
        ])
        result = run_loop(GOAL, self.workspace, sink, self.settings(),
                          chat=chat)

        self.assertEqual(result.status, "complete")
        self.assertEqual(len(sink.iterations), 1)
        # Completion only: 20, not 120 (prompt 100 is not counted).
        self.assertEqual(sink.iterations[0]["tokens"], 20)

    def test_total_spans_multiple_steps_in_one_iteration(self):
        sink = MemorySink()
        chat = FakeChat([
            {"content": "", "tool_calls": [
                tool_call("c1", "read_file", {"path": "GOAL.md"})],
             "usage": self.USAGE_A},
            {"content": "<promise>COMPLETE</promise>", "tool_calls": [],
             "usage": self.USAGE_B},
        ])
        result = run_loop(GOAL, self.workspace, sink, self.settings(),
                          chat=chat)

        self.assertEqual(result.status, "complete")
        self.assertEqual(result.iterations, 1)
        # Completion only: 20 (step 1) + 50 (step 2) = 70. The prompts
        # (100, then 300) are the growing context and are never summed.
        self.assertEqual(sink.iterations[0]["tokens"], 70)

    def test_tokens_none_when_no_call_reports_usage(self):
        sink = MemorySink()
        chat = FakeChat([
            {"content": "<promise>COMPLETE</promise>", "tool_calls": []},
        ])
        result = run_loop(GOAL, self.workspace, sink, self.settings(),
                          chat=chat)

        self.assertEqual(result.status, "complete")
        self.assertIsNone(sink.iterations[0]["tokens"])

    def test_malformed_usage_is_skipped(self):
        sink = MemorySink()
        chat = FakeChat([
            {"content": "", "tool_calls": [
                tool_call("c1", "read_file", {"path": "GOAL.md"})],
             "usage": {"prompt_tokens": "lots",
                       "completion_tokens": None}},
            {"content": "<promise>COMPLETE</promise>", "tool_calls": [],
             "usage": self.USAGE_A},
        ])
        result = run_loop(GOAL, self.workspace, sink, self.settings(),
                          chat=chat)

        self.assertEqual(result.status, "complete")
        # The malformed call contributes nothing; only USAGE_A counts
        # (completion 20, not prompt-inclusive 120).
        self.assertEqual(sink.iterations[0]["tokens"], 20)

    def test_totals_are_reset_between_iterations(self):
        sink = MemorySink()
        chat = FakeChat([
            {"content": "still working", "tool_calls": [],
             "usage": self.USAGE_A},
            {"content": "still working", "tool_calls": [],
             "usage": self.USAGE_A},
        ])
        result = run_loop(GOAL, self.workspace, sink,
                          self.settings(max_iterations=2), chat=chat)

        self.assertEqual(result.status, "failed")
        self.assertEqual(result.iterations, 2)
        # Each iteration reports its own completion sum (20), not a
        # running sum.
        self.assertEqual(sink.iterations[0]["tokens"], 20)
        self.assertEqual(sink.iterations[1]["tokens"], 20)

    def test_growing_prompt_is_not_summed(self):
        # Goal T2 regression: the prompt grows monotonically within an
        # iteration (every call re-sends the whole conversation). The
        # old arithmetic summed prompt+completion per call and inflated
        # the total by an order of magnitude; the recorded total must
        # be the completion sum only.
        sink = MemorySink()
        chat = FakeChat([
            {"content": "", "tool_calls": [
                tool_call("c1", "read_file", {"path": "GOAL.md"})],
             "usage": {"prompt_tokens": 1000, "completion_tokens": 30}},
            {"content": "", "tool_calls": [
                tool_call("c2", "read_file", {"path": "PROGRESS.md"})],
             "usage": {"prompt_tokens": 2500, "completion_tokens": 40}},
            {"content": "<promise>COMPLETE</promise>", "tool_calls": [],
             "usage": {"prompt_tokens": 4000, "completion_tokens": 50}},
        ])
        result = run_loop(GOAL, self.workspace, sink, self.settings(),
                          chat=chat)

        self.assertEqual(result.status, "complete")
        # 30 + 40 + 50 = 120 completion tokens. The old summing would
        # have reported 1350 + 2540 + 4050 = 7940.
        self.assertEqual(sink.iterations[0]["tokens"], 120)


class TestResultObject(EngineTestBase):
    def test_result_is_loop_result(self):
        sink = MemorySink()
        chat = FakeChat([
            {"content": "<promise>COMPLETE</promise>", "tool_calls": []},
        ])
        result = run_loop(GOAL, self.workspace, sink, self.settings(),
                          chat=chat)
        self.assertIsInstance(result, LoopResult)
        self.assertEqual(result.status, "complete")
        self.assertEqual(result.error, "")


if __name__ == "__main__":
    unittest.main()