"""Forced end-of-iteration progress phase: the out-of-band signal.

When the per-run ``force_progress_event`` is set, the step loop ends
the work phase at the next step boundary: the progress phase is
injected early (payload marked ``forced``) and, in a FORCED progress
phase only, COMPLETE/BLOCKED markers are honored — the forced report
is the iteration's natural end. The unforced (step-count-triggered)
progress phase keeps ignoring the markers.

Run with:  python -m unittest ralphman.loop.tests.test_engine_force_progress -v
"""

from __future__ import annotations

import sys
import unittest
import threading

from ralphman.loop.engine import run_loop  # noqa: E402
from ralphman.loop.sinks import MemorySink  # noqa: E402

from ralphman.loop.tests.engine_test_base import GOAL, EngineTestBase  # noqa: E402
from ralphman.loop.tests.fakes import FakeChat, tool_call  # noqa: E402


def _work_turn(call_id: str, line: int) -> dict:
    """One working step: a read of a distinct line (never a duplicate)."""
    return {"content": "", "tool_calls": [
        tool_call(call_id, "read_file",
                  {"path": "GOAL.md", "start_line": line,
                   "end_line": line})]}


class TestForcedProgress(EngineTestBase):
    def test_force_event_mid_iteration_injects_progress_phase_early(
            self):
        # max_steps=6, progress_steps=2: the unforced progress phase
        # would start at step 5. The force event is set during the
        # first work step, so it must be observed at the step-2
        # boundary instead. Exactly progress_steps turns remain: the
        # model then declares COMPLETE to end the forced phase.
        force = threading.Event()
        turns = {"n": 0}
        seen_messages = []

        def chat(messages):
            turns["n"] += 1
            seen_messages.append(list(messages))
            if turns["n"] == 1:
                force.set()
                return _work_turn("c1", 1)
            if turns["n"] == 3:
                return {"content": "<promise>COMPLETE</promise>",
                        "tool_calls": []}
            return _work_turn("c%d" % turns["n"], turns["n"])

        sink = MemorySink()
        result = run_loop(GOAL, self.workspace, sink, self.settings(),
                          force_progress_event=force, chat=chat)
        self.assertEqual(result.status, "complete")
        phase_events = [e for e in sink.events if e["kind"] == "progress_phase"]
        self.assertEqual(len(phase_events), 1)
        self.assertEqual(phase_events[0]["iteration"], 1)
        self.assertEqual(phase_events[0]["step"], 2)
        self.assertEqual(phase_events[0]["payload"]["forced"], True)
        self.assertEqual(phase_events[0]["payload"]["progress_steps"],
                         self.settings().progress_steps)
        # Exactly progress_steps turns ran in the forced phase.
        self.assertEqual(turns["n"], 1 + self.settings().progress_steps)
        # The forced-phase instruction was injected as a user message
        # on the last call the model saw.
        self.assertTrue(any(
            "end-of-iteration phase" in (m.get("content") or "")
            for m in seen_messages[-1]))

    def test_force_event_forced_phase_honors_complete_marker(self):
        force = threading.Event()
        force.set()
        turns = {"n": 0}

        def chat(messages):
            turns["n"] += 1
            if turns["n"] == 1:
                return _work_turn("c1", 1)
            if turns["n"] == 2:
                return {"content": "<promise>COMPLETE</promise>",
                        "tool_calls": []}
            return _work_turn("cX", 9)

        sink = MemorySink()
        result = run_loop(GOAL, self.workspace, sink, self.settings(),
                          force_progress_event=force, chat=chat)
        self.assertEqual(result.status, "complete")
        self.assertIn("complete", sink.kinds(1))
        self.assertNotIn("complete_ignored", sink.kinds(1))
        # The run ended at the marker: exactly two turns ran.
        self.assertEqual(turns["n"], 2)

    def test_force_event_forced_phase_honors_blocked_marker(self):
        force = threading.Event()
        turns = {"n": 0}

        def chat(messages):
            turns["n"] += 1
            if turns["n"] == 1:
                force.set()
                return _work_turn("c1", 1)
            return {"content": "<promise>BLOCKED</promise>",
                    "tool_calls": []}

        sink = MemorySink()
        result = run_loop(GOAL, self.workspace, sink, self.settings(),
                          force_progress_event=force, chat=chat)
        self.assertEqual(result.status, "failed")
        self.assertIn("blocked", result.error)
        self.assertIn("blocked", sink.kinds(1))
        self.assertNotIn("blocked_ignored", sink.kinds(1))

    def test_unset_force_event_changes_nothing(self):
        # Same script as the unforced baseline: the progress phase
        # starts at step 5 (step count), carries forced=False, and a
        # COMPLETE marker inside it is ignored.
        chat = FakeChat([
            _work_turn("c1", 1),
            _work_turn("c2", 2),
            _work_turn("c3", 3),
            _work_turn("c4", 4),
            {"content": "<promise>COMPLETE</promise>", "tool_calls": []},
            _work_turn("c6", 6),
        ])
        sink = MemorySink()
        result = run_loop(GOAL, self.workspace, sink, self.settings(),
                          chat=chat)
        self.assertEqual(result.status, "failed")  # step_limit per iteration
        phase = sink.find("progress_phase", 1)
        self.assertEqual(phase["step"], 5)
        self.assertEqual(phase["payload"]["forced"], False)
        self.assertIn("complete_ignored", sink.kinds(1))

    def test_force_after_unforced_phase_keeps_marker_ignoring(self):
        # The force event arrives only after the unforced progress
        # phase already started: the phase stays unforced (the marker
        # rule is per-phase), so COMPLETE is still ignored.
        force = threading.Event()
        turns = {"n": 0}

        def chat(messages):
            turns["n"] += 1
            if turns["n"] == 5:
                force.set()
                return {"content": "<promise>COMPLETE</promise>",
                        "tool_calls": []}
            return _work_turn("c%d" % turns["n"], turns["n"])

        sink = MemorySink()
        result = run_loop(GOAL, self.workspace, sink, self.settings(),
                          force_progress_event=force, chat=chat)
        self.assertEqual(result.status, "failed")  # step_limit
        phase = sink.find("progress_phase", 1)
        self.assertEqual(phase["payload"]["forced"], False)
        self.assertIn("complete_ignored", sink.kinds(1))

    def test_cancellation_still_wins_over_forced_progress(self):
        # The force signal is observed only at step boundaries and
        # cancellation wins over everything: setting both means the
        # loop stops.
        force = threading.Event()
        cancel = threading.Event()
        turns = {"n": 0}

        def chat(messages):
            turns["n"] += 1
            force.set()
            cancel.set()
            return _work_turn("c1", 1)

        sink = MemorySink()
        result = run_loop(GOAL, self.workspace, sink, self.settings(),
                          cancel, chat=chat,
                          force_progress_event=force)
        self.assertEqual(result.status, "stopped")
        self.assertNotIn("progress_phase", sink.kinds(1))


if __name__ == "__main__":
    unittest.main()
