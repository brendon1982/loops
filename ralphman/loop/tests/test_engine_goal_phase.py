"""The loop engine's ``goal_phase`` status events.

The engine announces its two in-flight phases so the board's goal
dialog can label its status indicator: a ``goal_phase`` event with
``{"phase": "thinking"}`` just before every model call, and
``{"phase": "executing"}`` at the start of every tool execution
(alongside the ``tool_call`` row). Blocked calls never execute and emit
no executing phase.

Run with:  python -m unittest ralphman.loop.tests.test_engine_goal_phase -v
"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "..", ".."))

from shared import network_guard  # noqa: E402


def setUpModule():
    """Install the per-module network guard."""
    network_guard.setUpModule()


def tearDownModule():
    """Uninstall the per-module network guard."""
    network_guard.tearDownModule()

from ralphman.loop.engine import run_loop  # noqa: E402
from ralphman.loop.sinks import MemorySink  # noqa: E402

from ralphman.loop.tests.engine_test_base import GOAL, EngineTestBase  # noqa: E402
from ralphman.loop.tests.fakes import FakeChat, tool_call  # noqa: E402


def _phases(sink: MemorySink) -> list[str]:
    """The phase values of every ``goal_phase`` event, in order."""
    return [e["payload"]["phase"] for e in sink.events
            if e["kind"] == "goal_phase"]


def _tool_turn(call_id: str, name: str, arguments: dict) -> dict:
    return {"content": "",
            "tool_calls": [tool_call(call_id, name, arguments)]}


class GoalPhaseSequenceTests(EngineTestBase):
    def test_phase_sequence_for_model_tool_final_reply(self):
        # Scripted conversation: model call -> one tool call -> final
        # reply. The expected phase sequence is thinking (before the
        # first call), executing (at the tool), thinking (before the
        # second call).
        sink = MemorySink()
        chat = FakeChat([
            _tool_turn("c1", "read_file", {"path": "GOAL.md"}),
            {"content": "<promise>COMPLETE</promise>", "tool_calls": []},
        ])
        result = run_loop(GOAL, self.workspace, sink, self.settings(),
                          chat=chat)
        self.assertEqual(result.status, "complete")
        self.assertEqual(_phases(sink),
                         ["thinking", "executing", "thinking"])

    def test_phase_events_straddle_the_model_call_and_the_tool_run(self):
        # Positional check: each thinking event precedes its
        # model_message, each executing event precedes its tool_call,
        # and the phases never trail behind the work they announce.
        sink = MemorySink()
        chat = FakeChat([
            _tool_turn("c1", "read_file", {"path": "GOAL.md"}),
            _tool_turn("c2", "read_file", {"path": "PROGRESS.md"}),
            {"content": "<promise>COMPLETE</promise>", "tool_calls": []},
        ])
        run_loop(GOAL, self.workspace, sink, self.settings(), chat=chat)
        kinds = sink.kinds(1)
        self.assertEqual(kinds, [
            "iteration_start",
            "system_prompt",
            "goal_phase", "model_message",
            "goal_phase", "tool_call", "tool_result",
            "goal_phase", "model_message",
            "goal_phase", "tool_call", "tool_result",
            "goal_phase", "model_message",
            "complete",
        ])
        # Each executing phase belongs to the tool call that follows
        # it (the event immediately before every tool_call row).
        for i, event in enumerate(sink.events):
            if event["kind"] == "tool_call":
                preceding = sink.events[i - 1]
                self.assertEqual(preceding["kind"], "goal_phase")
                self.assertEqual(preceding["payload"]["phase"],
                                 "executing")
                self.assertEqual(preceding["iteration"], event["iteration"])
                self.assertEqual(preceding["step"], event["step"])

    def test_two_tool_calls_in_one_turn_emit_one_executing_each(self):
        # One model call, two calls in its turn: one executing phase
        # per executed call (the phase marks the per-call boundary,
        # not the whole turn).
        sink = MemorySink()
        chat = FakeChat([
            {"content": "", "tool_calls": [
                tool_call("c1", "read_file", {"path": "GOAL.md"}),
                tool_call("c2", "read_file", {"path": "PROGRESS.md"}),
            ]},
            {"content": "<promise>COMPLETE</promise>", "tool_calls": []},
        ])
        run_loop(GOAL, self.workspace, sink, self.settings(), chat=chat)
        self.assertEqual(_phases(sink),
                         ["thinking", "executing", "executing", "thinking"])

    def test_blocked_call_emits_no_executing_phase(self):
        # A duplicate-blocked call never executes: no executing phase
        # for it (the block path emits duplicate_blocked instead).
        sink = MemorySink()
        chat = FakeChat([
            {"content": "", "tool_calls": [
                tool_call("c1", "read_file", {"path": "GOAL.md",
                                             "start_line": 1,
                                             "end_line": 1})]},
            {"content": "", "tool_calls": [
                tool_call("c2", "read_file", {"path": "GOAL.md",
                                             "start_line": 1,
                                             "end_line": 1})]},
            {"content": "", "tool_calls": [
                tool_call("c3", "read_file", {"path": "GOAL.md",
                                             "start_line": 1,
                                             "end_line": 1})]},
            {"content": "<promise>COMPLETE</promise>", "tool_calls": []},
        ])
        run_loop(GOAL, self.workspace, sink,
                 self.settings(duplicate_detection_enabled=True,
                               duplicate_warn_at=2, duplicate_block_at=3,
                               duplicate_stop_at=4),
                 chat=chat)
        # The third identical read is blocked before executing (no
        # executing phase for it). The block injects a reflection
        # re-ask, so there is one extra thinking phase for that fourth
        # model call: four thinking phases, two executions.
        self.assertEqual(_phases(sink),
                         ["thinking", "executing", "thinking",
                          "executing", "thinking", "thinking"])
        kinds = sink.kinds(1)
        self.assertIn("duplicate_warning", kinds)
        self.assertIn("duplicate_blocked", kinds)


if __name__ == "__main__":
    unittest.main()
