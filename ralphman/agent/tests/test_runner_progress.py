"""Agent runner progress-record tests: prompt injection + tool dispatch.

The runner's ``progress_store`` wiring (goal: per-feature reviewer
progress record): every iteration's system prompt carries the record's
prompt-capped text under ``## Progress record``, and the
``progress_update`` tool executes against the store the coordinator
passed in.

Runner semantics note: an iteration ends when the model replies with
text and no tool calls; a tool-call reply (even with content) keeps the
iteration going, and an empty reply with no calls fails the run. So a
tool call and the final text reply are STEPS of the SAME iteration —
the runner rebuilds the system prompt per iteration, not per step. To
prove the record is read fresh every iteration, the test runs the agent
twice over the same store: run 1's tool call updates the record, and
run 2's iteration-1 prompt must carry the fresh text.

Run with:  python -m unittest ralphman.agent.tests.test_runner_progress -v
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "..", ".."))

from ralphman.loop.progress_store import ProgressStore  # noqa: E402
from ralphman.loop.sinks import MemorySink  # noqa: E402

from ralphman.loop.tests.fakes import FakeChat, tool_call  # noqa: E402

from ralphman.agent.tests.runner_test_base import RunnerTestBase  # noqa: E402


class TestProgressRecord(RunnerTestBase):
    def setUp(self):
        super().setUp()
        self.progress_store = ProgressStore(
            os.path.join(self.tmpdir, "progress.db"))

    def test_next_run_prompt_carries_previous_run_update(self):
        # Run 1 appends to the record via ``progress_update``; run 2's
        # iteration-1 system prompt must carry the fresh text (the
        # runner reads ``read_for_prompt()`` every iteration, before
        # building the prompt).
        self.progress_store.append("## Round 1\n\nRound 1 header text")

        # Run 1: one tool call (step 1) then the final text reply
        # (step 2) — both steps of iteration 1.
        sink1 = MemorySink()
        chat1 = FakeChat([
            {"content": "", "tool_calls": [
                tool_call("c1", "progress_update",
                          {"content": "SENTINEL-PROGRESS-UPDATE"})]},
            {"content": "done", "tool_calls": []},
        ])
        result1 = self.run_agent(chat1, sink1,
                                 progress_store=self.progress_store)

        self.assertEqual(result1.status, "complete")
        self.assertEqual(result1.iterations, 1)
        self.assertEqual(result1.steps, 2)
        # The tool wrote through the store (append semantics).
        self.assertIn("SENTINEL-PROGRESS-UPDATE",
                      self.progress_store.read())
        # Run 1's prompt carries the record as it was BEFORE the run's
        # own tool call (the prompt is built before the iteration runs).
        prompt1 = sink1.find("system_prompt", 1)
        self.assertIsNotNone(prompt1)
        self.assertIn("## Progress record", prompt1["payload"]["content"])
        self.assertIn("Round 1 header text",
                      prompt1["payload"]["content"])
        self.assertNotIn("SENTINEL-PROGRESS-UPDATE",
                         prompt1["payload"]["content"])

        # Run 2 over the same store: its iteration-1 prompt must carry
        # the record as updated by run 1's tool call.
        sink2 = MemorySink()
        chat2 = FakeChat([{"content": "done", "tool_calls": []}])
        result2 = self.run_agent(chat2, sink2,
                                 progress_store=self.progress_store)

        self.assertEqual(result2.status, "complete")
        prompt2 = sink2.find("system_prompt", 1)
        self.assertIsNotNone(prompt2)
        self.assertIn("## Progress record", prompt2["payload"]["content"])
        self.assertIn("SENTINEL-PROGRESS-UPDATE",
                      prompt2["payload"]["content"])

    def test_round_scoped_wiring_reads_and_writes_only_its_round(self):
        # Goal 16: with ``progress_round`` set, the run's wiring is
        # round-scoped — the prompt-capped read and the
        # ``progress_update`` write both target that round's row only.
        # The tool itself stays store-agnostic; the round dimension
        # lives entirely in the wiring callables.
        self.progress_store.append("Round 1 text", round=1)
        self.progress_store.append("Round 2 text", round=2)

        sink = MemorySink()
        chat = FakeChat([
            {"content": "", "tool_calls": [
                tool_call("c1", "progress_update",
                          {"content": "SENTINEL-ROUND-SCOPED"})]},
            {"content": "done", "tool_calls": []},
        ])
        result = self.run_agent(chat, sink,
                                progress_store=self.progress_store,
                                progress_round=2)

        self.assertEqual(result.status, "complete")
        # The write landed in round 2's row, not round 1's.
        self.assertIn("SENTINEL-ROUND-SCOPED", self.progress_store.read(round=2))
        self.assertNotIn("SENTINEL-ROUND-SCOPED",
                         self.progress_store.read(round=1))
        # The prompt carried only round 2's text (the round-scoped
        # read), not the concatenated view.
        prompt = sink.find("system_prompt", 1)
        self.assertIsNotNone(prompt)
        self.assertIn("Round 2 text", prompt["payload"]["content"])
        self.assertNotIn("Round 1 text", prompt["payload"]["content"])

    def test_no_store_keeps_the_minimal_prompt(self):
        # Without a progress store there is no progress section and no
        # ``progress_update`` write path (the tool reports the error).
        sink = MemorySink()
        chat = FakeChat([
            {"content": "", "tool_calls": [
                tool_call("c1", "progress_update",
                          {"content": "should not land"})]},
            {"content": "done", "tool_calls": []},
        ])
        result = self.run_agent(chat, sink)

        self.assertEqual(result.status, "complete")
        prompt1 = sink.find("system_prompt", 1)
        self.assertNotIn("## Progress record",
                         prompt1["payload"]["content"])