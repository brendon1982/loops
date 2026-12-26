"""Engine iteration-lifecycle tests: event sequence, cancellation, and
result statuses.

Run with:  python -m unittest ralphman.loop.tests.test_engine_iteration -v
"""

from __future__ import annotations

import logging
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
                "goal_phase",
                "model_message",
                "goal_phase",
                "tool_call",
                "tool_result",
                "goal_phase",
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

    def test_error_in_chat_is_logged_with_traceback(self):
        """The error event carries only the message; the server log must
        get the traceback, or an uncaught engine failure is invisible
        outside the goal DB."""
        sink = MemorySink()

        def boom(messages):
            raise RuntimeError("model exploded")

        with self.assertLogs("ralphman.loop.engine", level="ERROR") as ctx:
            run_loop(GOAL, self.workspace, sink, self.settings(),
                     chat=boom)
        joined = "\n".join(ctx.output)
        self.assertIn("loop run failed", joined)
        self.assertIn("model exploded", joined)
        # The traceback itself must be in the record.
        self.assertTrue(any(record.exc_info for record in ctx.records))
        # Identifying context: workspace and the run's id.
        self.assertIn(str(self.workspace), joined)
        error_event = sink.find("error")
        self.assertIn(error_event["run_id"], joined)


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


class TestRunIdentity(EngineTestBase):
    """Every run_loop call carries its own ``run_id`` end to end."""

    def test_two_runs_get_distinct_run_ids(self):
        sink = MemorySink()
        first = run_loop(
            GOAL, self.workspace, sink, self.settings(),
            chat=FakeChat([{"content": "<promise>COMPLETE</promise>",
                           "tool_calls": []}]))
        second = run_loop(
            GOAL, self.workspace, sink, self.settings(),
            chat=FakeChat([{"content": "<promise>COMPLETE</promise>",
                           "tool_calls": []}]))
        self.assertEqual(first.status, "complete")
        self.assertEqual(second.status, "complete")

        run_ids = {event["run_id"] for event in sink.events}
        self.assertEqual(len(run_ids), 2)
        run_ids = {row["run_id"] for row in sink.iterations}
        self.assertEqual(len(run_ids), 2)
        # Every event of one run shares exactly one id.
        per_run = {}
        for event in sink.events:
            per_run.setdefault(event["run_id"], set()).add(
                event["kind"])
        for _run_id, kinds in per_run.items():
            self.assertIn("iteration_start", kinds)

    def test_retry_run_keeps_previous_runs_iteration_rows(self):
        # The overwrite bug, proven at the engine level: run 1 stops at
        # iteration 1, run 2 (the retry) redoes iteration 1 — the
        # iterations rows must not collide, and both runs' rows must
        # survive in the sink.
        sink = MemorySink()
        cancel = threading.Event()
        cancel.set()
        run_loop(GOAL, self.workspace, sink, self.settings(),
                 chat=FakeChat([{"content": "ignored", "tool_calls": []}]),
                 cancel_event=cancel)
        run_loop(GOAL, self.workspace, sink, self.settings(),
                 chat=FakeChat([{"content": "<promise>COMPLETE</promise>",
                                 "tool_calls": []}]))

        rows = [(row["run_id"], row["number"]) for row in sink.iterations]
        self.assertEqual(len(set(rows)), len(rows),
                         "iteration rows must not share (run_id, number)")
        numbers = [row["number"] for row in sink.iterations]
        self.assertIn(1, numbers)
        statuses = {row["status"] for row in sink.iterations}
        self.assertIn("stopped", statuses)
        self.assertIn("complete", statuses)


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
