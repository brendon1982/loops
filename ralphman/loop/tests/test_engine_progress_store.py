"""Engine progress-store tests: with a ``ProgressStore``, the progress
record lives in the goal DB.

The system prompt's progress section comes from the store, the
``progress_update`` tool writes to the store, stuck/blocked notes
land in the store, and ``PROGRESS.md`` is never read or written.

Run with:  python -m unittest ralphman.loop.tests.test_engine_progress_store -v
"""

from __future__ import annotations

import os
import sys
import unittest

from ralphman.loop.engine import run_loop  # noqa: E402
from ralphman.loop.sinks import MemorySink  # noqa: E402

from ralphman.loop.tests.engine_test_base import GOAL, EngineTestBase  # noqa: E402
from ralphman.loop.tests.fakes import FakeChat, tool_call  # noqa: E402


class TestProgressStorePath(EngineTestBase):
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

    def test_configured_progress_limit_triggers_condensation_notice(self):
        # A record over the configured ``progress_limit`` reaches the
        # model as the reactive condensation instruction (no record
        # content in the prompt).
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
        self.assertIn("exceeds the prompt limit", content)
        self.assertIn('progress_update mode "read"', content)
        # The record is not in the prompt (the notice replaces it).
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


if __name__ == "__main__":
    unittest.main()
