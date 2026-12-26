"""Forced end-of-iteration progress phase: the out-of-band signal.

When the per-run ``force_progress_event`` is set, the step loop ends
the work phase at the next step boundary: the progress phase is
injected early (payload marked ``forced``) and, in a FORCED progress
phase only, COMPLETE/BLOCKED markers are honored — the forced report
is the iteration's natural end. The unforced (step-count-triggered)
progress phase keeps ignoring the markers.

The latch is one-shot for the iteration it arrives in: it is consumed
when that iteration's work phase ends early, and discarded when it
arrives mistimed (during the progress phase, or between iterations) —
it must never fire in a later iteration.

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


class TestForceLatchOneShotPerIteration(EngineTestBase):
    """The latch is consumed or discarded within its iteration.

    A force request affects exactly ONE iteration: consumed when that
    iteration's work phase ends early (the forced phase runs there),
    discarded when it arrives mistimed (during the progress phase, or
    between iterations) — never inherited by the next iteration.
    """

    def _settings(self, **overrides):
        # Two iterations; each iteration has the standard 4 work steps
        # + 2 progress steps (max_steps=6, progress_steps=2).
        base = dict(max_iterations=2, interval=0)
        base.update(overrides)
        return self.settings(**base)

    @staticmethod
    def _progress_turn(call_id: str) -> dict:
        """One progress-phase turn: a ``progress_update`` call.

        A plain-text reply would end the iteration (``no_action``);
        a tool call keeps the phase running for its full step count.
        """
        return {"content": "", "tool_calls": [
            tool_call(call_id, "progress_update",
                      {"mode": "append", "content": "iteration summary"})]}

    def test_latch_set_mid_work_phase_is_consumed_by_its_iteration(
            self):
        # Arrival #1: set during iteration 1's work phase. Iteration 1
        # gets the forced phase (step 2); the latch is consumed there,
        # so iteration 2's phase is step-count-triggered and unforced.
        force = threading.Event()
        turns = {"n": 0}

        def chat(messages):
            turns["n"] += 1
            n = turns["n"]
            if n == 1:  # iteration 1's only work step (step 1)
                force.set()  # the latch arrives mid-work-phase
                return _work_turn("c1", 1)
            if n in (2, 3):  # iteration 1's forced phase (steps 2-3)
                return self._progress_turn("p%d" % n)
            if n in (4, 5, 6, 7):  # iteration 2's work steps (1-4)
                return _work_turn("c%d" % n, n)
            if n in (8, 9):  # iteration 2's progress phase (steps 5-6)
                return self._progress_turn("p%d" % n)
            return _work_turn("cx%d" % n, n)

        sink = MemorySink()
        result = run_loop(GOAL, self.workspace, sink, self._settings(),
                          force_progress_event=force, chat=chat)
        self.assertEqual(result.status, "failed")  # max iterations
        forced = [e for e in sink.events
                  if e["kind"] == "progress_phase"
                  and e["payload"]["forced"]]
        self.assertEqual(len(forced), 1)
        self.assertEqual(forced[0]["iteration"], 1)
        # The forced phase started at the step-2 boundary (the latch
        # was set during the first work step).
        self.assertEqual(forced[0]["step"], 2)
        # Iteration 2's phase is the natural one: unforced, and it
        # started by step count (step 5), not by the leftover latch.
        phase2 = sink.find("progress_phase", 2)
        self.assertIsNotNone(phase2)
        self.assertEqual(phase2["step"], 5)
        self.assertEqual(phase2["payload"]["forced"], False)
        # Turn totals: each iteration runs its full 6-step budget
        # (12 turns total). An inherited latch would have injected a
        # second forced phase into iteration 2 at step 1 and cut it
        # short — the count of progress_phase events (above) is the
        # real leak detector; the turn total just pins that neither
        # iteration ended early.
        self.assertEqual(turns["n"], 12)

    def test_latch_set_during_progress_phase_is_discarded(self):
        # Arrival #2: the latch is set while iteration 1 is already in
        # its (unforced) progress phase — a mistimed arrival. It must
        # not queue up: iteration 2 starts unforced.
        force = threading.Event()
        turns = {"n": 0}

        def chat(messages):
            turns["n"] += 1
            n = turns["n"]
            if n in (1, 2, 3, 4):  # iteration 1's work steps (1-4)
                return _work_turn("c%d" % n, n)
            if n in (5, 6):  # iteration 1's progress phase (steps 5-6)
                if n == 5:  # the latch arrives mid-phase
                    force.set()
                return self._progress_turn("p%d" % n)
            if n in (7, 8, 9, 10):  # iteration 2's work steps (1-4)
                return _work_turn("c%d" % n, n)
            if n in (11, 12):  # iteration 2's progress phase (steps 5-6)
                return self._progress_turn("p%d" % n)
            return _work_turn("cx%d" % n, n)

        sink = MemorySink()
        result = run_loop(GOAL, self.workspace, sink, self._settings(),
                          force_progress_event=force, chat=chat)
        self.assertEqual(result.status, "failed")  # max iterations
        # Iteration 1's phase is unforced (the phase was already
        # running when the latch arrived).
        phase1 = sink.find("progress_phase", 1)
        self.assertEqual(phase1["payload"]["forced"], False)
        # Iteration 2 is likewise unforced: the discarded latch never
        # re-fired. The only forced event in the whole run is the one
        # in iteration 1... wait — no forced event exists at all here:
        # the latch arrived after iteration 1's phase had started.
        phase2 = sink.find("progress_phase", 2)
        self.assertEqual(phase2["step"], 5)
        self.assertEqual(phase2["payload"]["forced"], False)
        self.assertEqual(
            [e for e in sink.events
             if e["kind"] == "progress_phase" and e["payload"]["forced"]],
            [])
        self.assertEqual(turns["n"], 12)

    def test_latch_set_between_iterations_is_discarded(self):
        # Arrival #3: the latch arrives GENUINELY after iteration 1's
        # ``run_iteration`` has returned — the engine calls the sink's
        # ``iteration_finish`` hook in the inter-iteration window
        # (before the ``interval`` wait), which is where the latch is
        # set here. A request landing in that window is mistimed by
        # definition (a misclick): iteration 2 must start unforced.
        force = threading.Event()
        turns = {"n": 0}

        class BetweenIterationsSink(MemorySink):
            def iteration_finish(self, run_id, number, status, created,
                                 steps=None, tokens=None):
                super().iteration_finish(
                    run_id, number, status, created,
                    steps=steps, tokens=tokens)
                if number == 1:
                    # strictly after run_iteration returned, before
                    # the engine's interval wait — the true window
                    force.set()

        def chat(messages):
            turns["n"] += 1
            n = turns["n"]
            if n in (1, 2, 3, 4):  # iteration 1's work steps (1-4)
                return _work_turn("c%d" % n, n)
            if n in (5, 6):  # iteration 1's progress phase (steps 5-6)
                return self._progress_turn("p%d" % n)
            if n in (7, 8, 9, 10):  # iteration 2's work steps (1-4)
                return _work_turn("c%d" % n, n)
            if n in (11, 12):  # iteration 2's progress phase (steps 5-6)
                return self._progress_turn("p%d" % n)
            return _work_turn("cx%d" % n, n)

        # interval > 0 so iteration 2 genuinely starts after the
        # inter-iteration wait, pinning the between-iterations window.
        settings = self._settings(interval=0.01)
        sink = BetweenIterationsSink()
        result = run_loop(GOAL, self.workspace, sink, settings,
                          force_progress_event=force, chat=chat)
        self.assertEqual(result.status, "failed")  # max iterations
        # Iteration 1 ended normally and iteration 2 started unforced:
        # the latch was discarded, not inherited.
        phase2 = sink.find("progress_phase", 2)
        self.assertEqual(phase2["step"], 5)
        self.assertEqual(phase2["payload"]["forced"], False)
        self.assertEqual(
            [e for e in sink.events
             if e["kind"] == "progress_phase" and e["payload"]["forced"]],
            [])
        self.assertEqual(turns["n"], 12)


if __name__ == "__main__":
    unittest.main()
