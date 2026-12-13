"""Agent runner end-of-iteration progress phase tests.

Mirrors the loop engine's phase logic (``ralphman/loop/steps.py``
``run_iteration``): when the run has a progress store and
``progress_steps > 0``, the last ``progress_steps`` steps of each
iteration form a dedicated phase — the phase message is appended, a
``progress_phase`` event is emitted, and a plain-text reply during the
phase does NOT complete the run. ``None``/0 (or no store) disables the
phase entirely.

Run with:  python -m unittest ralphman.agent.tests.test_runner_progress_phase -v
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "..", ".."))

from shared.prompts import progress_message  # noqa: E402

from ralphman.loop.progress_store import ProgressStore  # noqa: E402
from ralphman.loop.sinks import MemorySink  # noqa: E402

from ralphman.loop.tests.fakes import FakeChat, tool_call  # noqa: E402

from ralphman.agent.tests.runner_test_base import RunnerTestBase  # noqa: E402


class TestProgressPhase(RunnerTestBase):
    def setUp(self):
        super().setUp()
        self.progress_store = ProgressStore(
            os.path.join(self.tmpdir, "progress.db"))

    def test_phase_boundary_message_and_event(self):
        # max_steps=5, progress_steps=2 -> work_steps=3. Steps 1-3 are
        # working steps; step 4 appends the phase message and emits the
        # ``progress_phase`` event. The phase runs its steps (a text
        # reply inside it does not complete the run — the guard
        # ``continue``s), so the iteration ends on the step cap and the
        # run completes on a text reply in the next iteration.
        sink = MemorySink()
        chat = FakeChat([
            # Step 1: working tool call.
            {"content": "", "tool_calls": [
                tool_call("c1", "read_file", {"path": "missing.txt"})]},
            # Step 2: working tool call.
            {"content": "", "tool_calls": [
                tool_call("c2", "read_file", {"path": "missing.txt"})]},
            # Step 3: working tool call (work_steps=3).
            {"content": "", "tool_calls": [
                tool_call("c3", "read_file", {"path": "missing.txt"})]},
            # Step 4: inside the phase — a plain-text reply does NOT
            # complete the run (the phase guard ignores it).
            {"content": "still in the phase", "tool_calls": []},
            # Step 5: still inside the phase — the phase message is
            # still the last user message; the reply is ignored too.
            {"content": "still in the phase", "tool_calls": []},
            # Iteration 2, step 1: outside the phase — completes.
            {"content": "done", "tool_calls": []},
        ])
        result = self.run_agent(chat, sink, progress_steps=2,
                                max_steps=5, max_iterations=2,
                                progress_store=self.progress_store)

        # The run completed in iteration 2 (a text reply outside the
        # phase), not at step 4 inside it.
        self.assertEqual(result.status, "complete")
        self.assertEqual(result.iterations, 2)
        # ``AgentResult.steps`` is the run-wide total (iteration 1 spent
        # 5 steps, iteration 2 spent 1).
        self.assertEqual(result.steps, 6)

        # The phase event fired exactly once, at step 4.
        phase_events = [e for e in sink.events
                        if e["kind"] == "progress_phase"]
        self.assertEqual(len(phase_events), 1)
        self.assertEqual(phase_events[0]["iteration"], 1)
        self.assertEqual(phase_events[0]["step"], 4)
        self.assertEqual(phase_events[0]["payload"]["progress_steps"], 2)

        # The phase message was appended to the conversation at step 4
        # (the fourth chat call), and NOT at steps 1-3. ``FakeChat``
        # records the live message list, so snapshot each call's user
        # messages at the moment of the call (later appends would
        # otherwise pollute earlier snapshots).
        self.assertEqual(chat.user_snapshots[0],
                         ["Begin. Inspect the current workspace, then "
                          "work toward the goal. Use the tools for every "
                          "action."])
        self.assertEqual(len(chat.user_snapshots[1]), 1)
        self.assertEqual(len(chat.user_snapshots[2]), 1)
        self.assertEqual(chat.user_snapshots[3][-1], progress_message(2))
        # Iteration 2's conversation starts fresh: no phase message
        # before its first (completing) reply.
        self.assertEqual(chat.user_snapshots[5],
                         ["Begin. Inspect the current workspace, then "
                          "work toward the goal. Use the tools for every "
                          "action."])

    def test_text_reply_during_phase_does_not_complete(self):
        # A promise-style text reply during the phase is ignored (the
        # loop ignores complete/blocked promises there too): the run
        # keeps going and only completes on a text reply outside the
        # phase. Here the phase runs out its steps and the iteration
        # ends on the step cap; the run then fails on the iteration cap
        # rather than completing.
        sink = MemorySink()
        chat = FakeChat([
            # Step 1: working tool call (work_steps=1).
            {"content": "", "tool_calls": [
                tool_call("c1", "read_file", {"path": "missing.txt"})]},
            # Step 2: inside the phase — a COMPLETE promise must be
            # ignored, not honoured.
            {"content": "<promise>COMPLETE</promise>", "tool_calls": []},
        ])
        result = self.run_agent(chat, sink, progress_steps=1,
                                max_steps=2, max_iterations=1,
                                progress_store=self.progress_store)

        # The promise did not complete the run: the phase ran its step
        # and the iteration ended on the step cap.
        self.assertEqual(result.status, "failed")
        kinds1 = [e["kind"] for e in sink.events if e["iteration"] == 1]
        self.assertIn("step_limit", kinds1)
        self.assertNotIn("complete", kinds1)
        # The ignored reply was recorded as an event.
        ignored = next((e for e in sink.events
                        if e["kind"] == "complete_ignored"
                        and e["iteration"] == 1), None)
        self.assertIsNotNone(ignored)
        self.assertEqual(ignored["step"], 2)

    def test_phase_disabled_by_zero_or_none(self):
        # ``progress_steps=0`` (and ``None``) disables the phase even
        # with a store: every step is a working step and a text reply
        # completes immediately.
        for disabled in (0, None):
            with self.subTest(progress_steps=disabled):
                sink = MemorySink()
                chat = FakeChat([
                    {"content": "", "tool_calls": [
                        tool_call("c1", "read_file",
                                  {"path": "missing.txt"})]},
                    {"content": "done", "tool_calls": []},
                ])
                result = self.run_agent(
                    chat, sink, progress_steps=disabled,
                    progress_store=self.progress_store)

                self.assertEqual(result.status, "complete")
                self.assertEqual(result.steps, 2)
                self.assertNotIn(
                    "progress_phase",
                    [e["kind"] for e in sink.events
                     if e["iteration"] == 1])
                # No phase message was ever appended.
                for call in chat.calls:
                    self.assertNotIn(progress_message(2),
                                     call[-1]["content"])

    def test_handover_iteration_two_prompt_carries_phase_update(self):
        # End-to-end handover proof: iteration 1's phase updates the
        # record via ``progress_update``; iteration 2's system prompt
        # (built fresh per iteration) must carry what the phase
        # appended.
        sink = MemorySink()
        chat = FakeChat([
            # Iteration 1, step 1: working tool call (work_steps=1).
            {"content": "", "tool_calls": [
                tool_call("c1", "read_file", {"path": "missing.txt"})]},
            # Iteration 1, step 2: the phase updates the record.
            {"content": "", "tool_calls": [
                tool_call("c2", "progress_update",
                          {"content": "PHASE-HANDOVER-SENTINEL"})]},
            # Iteration 1, step 3: the phase's summary reply — ignored
            # as a completion (phase guard), so the iteration ends on
            # the step cap and iteration 2 starts.
            {"content": "record updated", "tool_calls": []},
            # Iteration 2, step 1: completes immediately.
            {"content": "done", "tool_calls": []},
        ])
        result = self.run_agent(chat, sink, progress_steps=1,
                                max_steps=3, max_iterations=2,
                                progress_store=self.progress_store)

        # Iteration 1 ended on the step cap (the phase's summary reply
        # was ignored); iteration 2 completed.
        self.assertEqual(result.status, "complete")
        self.assertEqual(result.iterations, 2)
        self.assertIn("step_limit",
                      [e["kind"] for e in sink.events
                       if e["iteration"] == 1])

        # The phase's update landed in the store.
        self.assertIn("PHASE-HANDOVER-SENTINEL",
                      self.progress_store.read())

        # Iteration 1's prompt did NOT carry the sentinel (the prompt
        # is built before the iteration runs).
        prompt1 = next(e for e in sink.events
                       if e["kind"] == "system_prompt"
                       and e["iteration"] == 1)
        self.assertNotIn("PHASE-HANDOVER-SENTINEL",
                         prompt1["payload"]["content"])

        # Iteration 2's prompt DOES carry it — the actual handover.
        prompt2 = next((e for e in sink.events
                        if e["kind"] == "system_prompt"
                        and e["iteration"] == 2), None)
        self.assertIsNotNone(prompt2)
        self.assertIn("## Progress record", prompt2["payload"]["content"])
        self.assertIn("PHASE-HANDOVER-SENTINEL",
                      prompt2["payload"]["content"])


if __name__ == "__main__":
    import unittest

    unittest.main()