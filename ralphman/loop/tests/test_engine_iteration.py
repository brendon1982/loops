"""Engine iteration-lifecycle tests: event sequence, cancellation, and
result statuses.

Run with:  python -m unittest ralphman.loop.tests.test_engine_iteration -v
"""

from __future__ import annotations

import os
import sys
import unittest
import threading
import time

from ralphman.loop.engine import LoopResult, run_loop  # noqa: E402
from ralphman.loop.sinks import MemorySink  # noqa: E402

from ralphman.loop.tests.engine_test_base import GOAL, EngineTestBase  # noqa: E402
from ralphman.loop.tests.fakes import FakeChat, tool_call  # noqa: E402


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

    def test_duplicate_ladder_disabled_emits_nothing(self):
        sink = MemorySink()
        # Same repeated read_file call, but the kill switch is off: no
        # warning, no block, no stuck result, no duplicate events.
        chat = FakeChat([
            {"content": "", "tool_calls": [
                tool_call("c1", "read_file", {"path": "GOAL.md"})]},
        ] * 6)
        result = run_loop(
            GOAL, self.workspace, sink,
            self.settings(duplicate_detection_enabled=False), chat=chat)
        kinds = sink.kinds(1)
        self.assertNotIn("duplicate_warning", kinds)
        self.assertNotIn("duplicate_blocked", kinds)
        self.assertNotIn("stuck", kinds)
        # No duplicate event of any kind was emitted.
        for event in sink.events:
            self.assertNotIn("duplicate", event["kind"])
        # Every call executed normally (step_limit ends the iteration).
        self.assertEqual(sum(1 for k in kinds if k == "tool_result"), 6)
        self.assertIn("step_limit", kinds)
        self.assertEqual(result.status, "failed")  # step_limit per iteration
        # No stuck note was appended to PROGRESS.md.
        progress = (self.workspace / "PROGRESS.md").read_text(encoding="utf-8")
        self.assertNotIn("## Stuck", progress)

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


class TestCommentsProvider(EngineTestBase):
    def test_provider_called_each_iteration(self):
        sink = MemorySink()
        chat = FakeChat([
            {"content": "working", "tool_calls": []},
            {"content": "<promise>COMPLETE</promise>", "tool_calls": []},
        ])
        calls = []

        def provider():
            calls.append(1)
            return []

        result = run_loop(GOAL, self.workspace, sink,
                          self.settings(max_iterations=2), chat=chat,
                          comments_provider=provider)
        self.assertEqual(result.status, "complete")
        self.assertEqual(result.iterations, 2)
        self.assertEqual(len(calls), 2)

    def test_comments_reach_next_iteration_prompt_not_current(self):
        sink = MemorySink()
        chat = FakeChat([
            {"content": "working", "tool_calls": []},
            {"content": "<promise>COMPLETE</promise>", "tool_calls": []},
        ])
        # The comment appears only from the second call onward: it was
        # "added" after iteration 1 started, so iteration 1's prompt
        # must not contain it.
        state = {"n": 0}

        def provider():
            state["n"] += 1
            if state["n"] >= 2:
                return [{"created": 1000000.0, "text": "MIDRUN-COMMENT"}]
            return []

        result = run_loop(GOAL, self.workspace, sink,
                          self.settings(max_iterations=2), chat=chat,
                          comments_provider=provider)
        self.assertEqual(result.status, "complete")
        prompt_1 = sink.find("system_prompt", 1)
        prompt_2 = sink.find("system_prompt", 2)
        self.assertNotIn("MIDRUN-COMMENT", prompt_1["payload"]["content"])
        self.assertIn("MIDRUN-COMMENT",
                      prompt_2["payload"]["content"])

    def test_failing_provider_does_not_kill_run(self):
        sink = MemorySink()
        chat = FakeChat([
            {"content": "<promise>COMPLETE</promise>", "tool_calls": []},
        ])

        def provider():
            raise RuntimeError("board store exploded")

        result = run_loop(GOAL, self.workspace, sink, self.settings(),
                          chat=chat, comments_provider=provider)
        self.assertEqual(result.status, "complete")
        prompt = sink.find("system_prompt", 1)
        self.assertNotIn("## User comments",
                         prompt["payload"]["content"])

    def test_run_context_timestamps_in_prompt(self):
        sink = MemorySink()
        chat = FakeChat([
            {"content": "<promise>COMPLETE</promise>", "tool_calls": []},
        ])
        result = run_loop(GOAL, self.workspace, sink, self.settings(),
                          chat=chat)
        self.assertEqual(result.status, "complete")
        prompt = sink.find("system_prompt", 1)
        content = prompt["payload"]["content"]
        self.assertIn("Iteration: 1", content)
        self.assertIn("Started: ", content)
        self.assertIn("Now: ", content)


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
