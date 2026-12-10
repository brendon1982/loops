"""Pipeline event sink tests: rows round-trip through board.db.

Also covers the end-to-end acceptance path: a bounded agent run with a
fake chat client logging its events into a board database.

Run with:  python -m unittest ralphman.agent.tests.test_sinks -v
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "..", "..", ".."))

from ralphman.agent.runner import run_agent  # noqa: E402
from ralphman.agent.sinks import PipelineEventSink  # noqa: E402
from ralphman.loop.settings import Settings  # noqa: E402

from ralphman.loop.tests.fakes import FakeChat, tool_call  # noqa: E402


class PipelineEventSinkTest(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-pipeline-sink-test-")
        self.db_path = os.path.join(self.tmpdir, "board.db")
        self.sink = PipelineEventSink(self.db_path, run_id=7)

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _insert_run(self):
        import sqlite3
        conn = sqlite3.connect(self.db_path)
        try:
            conn.execute(
                "INSERT INTO pipeline_runs (feature_id, round, status, "
                "started) VALUES ('f1', 1, 'running', 1.0)")
            conn.commit()
        finally:
            conn.close()

    def test_construction_migrates_board_schema(self):
        import sqlite3
        conn = sqlite3.connect(self.db_path)
        try:
            tables = {row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
        finally:
            conn.close()
        for expected in ("pipeline_runs", "pipeline_steps",
                         "pipeline_events", "goal_proposals", "cards"):
            self.assertIn(expected, tables)

    def test_events_round_trip(self):
        self._insert_run()
        self.sink.emit(1, "iteration_start", None, {"model": "m"}, 100.0)
        self.sink.emit(1, "tool_call", 2,
                       {"name": "read_file", "path": "GOAL.md"}, 101.5)
        self.sink.emit(2, "complete", 1, {"content": "done"}, 102.0)

        events = self.sink.events()
        self.assertEqual([e["kind"] for e in events],
                         ["iteration_start", "tool_call", "complete"])
        self.assertEqual([e["seq"] for e in events], [1, 2, 3])
        self.assertEqual([e["run_id"] for e in events], [7, 7, 7])
        self.assertEqual(events[1]["iteration"], 1)
        self.assertEqual(events[1]["step"], 2)
        self.assertEqual(events[1]["payload"],
                         {"name": "read_file", "path": "GOAL.md"})
        self.assertEqual(events[1]["created"], 101.5)

    def test_set_step_tags_subsequent_events(self):
        self._insert_run()
        self.sink.emit(1, "before", None, {}, 1.0)
        self.sink.set_step(42)
        self.sink.emit(1, "after", None, {}, 2.0)

        events = self.sink.events()
        self.assertIsNone(events[0]["step_id"])
        self.assertEqual(events[1]["step_id"], 42)

    def test_events_after_seq_pages(self):
        self._insert_run()
        for i in range(5):
            self.sink.emit(1, "tick", None, {"i": i}, float(i))
        page = self.sink.events(after_seq=2)
        self.assertEqual([e["seq"] for e in page], [3, 4, 5])

    def test_lifecycle_methods_are_noops(self):
        # The pipeline sink does not write run/step lifecycle rows; the
        # coordinator (goal 14) owns those.
        self.sink.iteration_start(1, 1.0)
        self.sink.iteration_finish(1, "complete", 2.0, steps=3)
        self.assertEqual(self.sink.events(), [])


class AgentRunEndToEndTest(unittest.TestCase):
    """A bounded agent run with a fake chat client logs events to board.db."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-agent-e2e-test-")
        self.workspace = Path(self.tmpdir)
        self.db_path = os.path.join(self.tmpdir, "board.db")

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_agent_run_logs_events_to_board_db(self):
        import sqlite3

        sink = PipelineEventSink(self.db_path, run_id=1)
        conn = sqlite3.connect(self.db_path)
        try:
            conn.execute(
                "INSERT INTO pipeline_runs (id, feature_id, round, status, "
                "started) VALUES (1, 'f1', 1, 'running', 1.0)")
            conn.execute(
                "INSERT INTO pipeline_steps (id, run_id, name, "
                "system_prompt) VALUES (1, 1, 'code', 'review it')")
            conn.commit()
        finally:
            conn.close()
        sink.set_step(1)

        chat = FakeChat([
            {"content": "", "tool_calls": [
                tool_call("c1", "read_file", {"path": "missing.txt"})]},
            {"content": "No problems found.", "tool_calls": []},
        ])
        settings = Settings(max_iterations=2, max_steps=4, interval=0.0)
        result = run_agent(
            "Review the change.", "You are a code reviewer.", sink,
            settings, workspace=self.workspace, chat=chat,
            shell=["sh", "-c"], shell_kind="posix", shell_label="sh -c",
        )

        self.assertEqual(result.status, "complete")
        self.assertEqual(result.final, "No problems found.")

        events = sink.events()
        kinds = [e["kind"] for e in events]
        self.assertEqual(kinds[:2], ["iteration_start", "system_prompt"])
        self.assertIn("tool_call", kinds)
        self.assertIn("tool_result", kinds)
        self.assertEqual(kinds[-1], "complete")
        for event in events:
            self.assertEqual(event["run_id"], 1)
            self.assertEqual(event["step_id"], 1)

        # The events also landed in the board database itself.
        conn = sqlite3.connect(self.db_path)
        try:
            rows = conn.execute(
                "SELECT COUNT(*) FROM pipeline_events WHERE run_id = 1"
            ).fetchone()
        finally:
            conn.close()
        self.assertEqual(rows[0], len(events))


if __name__ == "__main__":
    unittest.main()
