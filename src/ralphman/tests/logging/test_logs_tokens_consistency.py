#!/usr/bin/env python3
"""Engine ↔ Logs-screen token consistency.

The loop engine records each iteration's summed completion tokens into
the goal DB's ``iterations.tokens``, and the Logs screen
recomputes the same number from the exported ``iter-NN.jsonl`` assistant
events. Both must go through the shared
``shared.token_usage`` helper and agree for the same iteration.

These tests run the real loop engine against a fake chat with known
usage, persist through the real SqliteSink into a card's goal DB, export
the run with the real LogExporter, and assert the engine-recorded
``iterations.tokens`` equals the Logs screen's recomputed
``goals_api.read_run`` total.

Run with:  python -m unittest ralphman.tests.logging.test_logs_tokens_consistency -v
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))
sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "..", "migrations"))

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from ralphman.migrations import board_migrations  # noqa: E402,F401  (registers the schemas)
import ralphman.goals_api  # noqa: E402
goals_api = ralphman.goals_api  # noqa: F811
import ralphman.paths  # noqa: E402
paths = ralphman.paths  # noqa: F811
from db_template import BoardTemplateMixin  # noqa: E402
from ralphman.log_exporter import LogExporter  # noqa: E402

from ralphman.loop.engine import run_loop  # noqa: E402
from ralphman.loop.settings import Settings  # noqa: E402
from ralphman.loop.sinks import SqliteEventSink  # noqa: E402
from ralphman.loop.tests.fakes import FakeChat, tool_call  # noqa: E402

GOAL = "Goal: do the thing."


def _fid(store):
    """Create a feature and return its id (every card needs a parent)."""
    return store.create_feature("Feature")["id"]



class EngineLogsTokenConsistencyTest(BoardTemplateMixin, unittest.TestCase):
    """``iterations.tokens`` (engine) == ``iteration_tokens`` (Logs screen)."""

    def setUp(self):
        super().setUp()
        self.target_root = os.path.join(self.tmpdir, ".ralph")
        self.exporter = LogExporter(self.store, target_root=self.target_root)
        # goals_api reads run folders through paths.RUNS_DIR.
        self._orig_runs_dir = paths.RUNS_DIR
        paths.RUNS_DIR = self.target_root

    def tearDown(self):
        paths.RUNS_DIR = self._orig_runs_dir
        super().tearDown()

    def run_engine_into_card(self, script, max_iterations=3):
        """Run the loop engine against ``script`` into a card's goal DB.

        Returns ``(card, sink)``; the caller can read the engine-recorded
        ``iterations.tokens`` from the sink's goal DB.
        """
        workspace = Path(self.tmpdir) / "workspace"
        workspace.mkdir(exist_ok=True)
        (workspace / "GOAL.md").write_text(GOAL, encoding="utf-8")
        (workspace / "PROGRESS.md").write_text(
            "(PROGRESS.md is missing or empty)\n", encoding="utf-8")
        card = self.store.create_card("goal", column="todo", feature_id=_fid(self.store))
        sink = SqliteEventSink(card["goal_db"])
        settings = Settings(max_iterations=max_iterations, max_steps=6,
                            progress_steps=2, interval=0.0)
        result = run_loop(GOAL, workspace, sink, settings,
                          chat=FakeChat(script))
        return card, sink, result

    def export_and_read(self, card):
        """Flush the exporter and return the Logs screen's run detail."""
        self.exporter.flush_once()
        run = goals_api.read_run(os.listdir(paths.RUNS_DIR)[0])
        return run

    def iteration_tokens_from_db(self, goal_db):
        """The engine-recorded ``iterations.tokens`` rows, by number."""
        import migrations
        conn = migrations.connect(goal_db)
        try:
            rows = conn.execute(
                "SELECT number, tokens FROM iterations ORDER BY number"
            ).fetchall()
        finally:
            conn.close()
        return {number: tokens for number, tokens in rows}

    def test_engine_and_logs_agree_on_completion_sum(self):
        # Known usage: completions 20 + 50 = 70; prompts (100, 300) are
        # the growing context and must never be summed.
        card, sink, result = self.run_engine_into_card([
            {"content": "", "tool_calls": [
                tool_call("c1", "read_file", {"path": "GOAL.md"})],
             "usage": {"prompt_tokens": 100, "completion_tokens": 20,
                       "total_tokens": 120}},
            {"content": "<promise>COMPLETE</promise>", "tool_calls": [],
             "usage": {"prompt_tokens": 300, "completion_tokens": 50,
                       "total_tokens": 350}},
        ])
        self.assertEqual(result.status, "complete")

        engine_tokens = self.iteration_tokens_from_db(card["goal_db"])
        self.assertEqual(engine_tokens, {1: 70})

        run = self.export_and_read(card)
        self.assertEqual(run["iterations"], [1])
        # The Logs screen's recomputation matches the engine's record.
        self.assertEqual(run["iteration_tokens"], {"1": 70})

    def test_growing_prompt_agrees_and_is_not_summed(self):
        # Regression: the prompt grows monotonically within the
        # iteration. Both numbers must be the completion sum (120), not
        # the prompt-inclusive sum (7940).
        card, sink, result = self.run_engine_into_card([
            {"content": "", "tool_calls": [
                tool_call("c1", "read_file", {"path": "GOAL.md"})],
             "usage": {"prompt_tokens": 1000, "completion_tokens": 30}},
            {"content": "", "tool_calls": [
                tool_call("c2", "read_file", {"path": "PROGRESS.md"})],
             "usage": {"prompt_tokens": 2500, "completion_tokens": 40}},
            {"content": "<promise>COMPLETE</promise>", "tool_calls": [],
             "usage": {"prompt_tokens": 4000, "completion_tokens": 50}},
        ])
        self.assertEqual(result.status, "complete")

        engine_tokens = self.iteration_tokens_from_db(card["goal_db"])
        self.assertEqual(engine_tokens, {1: 120})

        run = self.export_and_read(card)
        self.assertEqual(run["iteration_tokens"], {"1": 120})

    def test_no_usage_reports_none_on_both_sides(self):
        # Runs recorded before usage existed: the engine records NULL
        # and the Logs screen recomputes None, so the UI hides the
        # tokens part instead of showing a misleading zero.
        card, sink, result = self.run_engine_into_card([
            {"content": "<promise>COMPLETE</promise>", "tool_calls": []},
        ])
        self.assertEqual(result.status, "complete")

        engine_tokens = self.iteration_tokens_from_db(card["goal_db"])
        self.assertEqual(engine_tokens, {1: None})

        run = self.export_and_read(card)
        self.assertEqual(run["iteration_tokens"], {"1": None})


if __name__ == "__main__":
    unittest.main()
