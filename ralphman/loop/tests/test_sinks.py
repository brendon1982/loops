"""SqliteEventSink tests: rows round-trip through the goal database.

Run with:  python -m unittest ralphman.loop.tests.test_sinks -v
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "..", ".."))

from ralphman.loop.sinks import MemorySink, SqliteEventSink  # noqa: E402
from tools.test_db import inspect_connect  # noqa: E402


class SqliteEventSinkTest(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-loop-sink-test-")
        self.db_path = os.path.join(self.tmpdir, "goaldb.db")
        self.sink = SqliteEventSink(self.db_path)

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_construction_migrates_goal_schema(self):
        conn = inspect_connect(self.db_path)
        try:
            tables = {row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
        finally:
            conn.close()
        for expected in ("goal", "iterations", "events", "exported"):
            self.assertIn(expected, tables)

    def test_events_round_trip(self):
        self.sink.emit(1, "iteration_start", None, {"model": "m"}, 100.0)
        self.sink.emit(1, "tool_call", 2,
                       {"name": "read_file", "path": "GOAL.md"}, 101.5)
        self.sink.emit(2, "complete", 1, {"content": "done"}, 102.0)

        events = self.sink.events()
        self.assertEqual([e["kind"] for e in events],
                         ["iteration_start", "tool_call", "complete"])
        self.assertEqual([e["seq"] for e in events], [1, 2, 3])
        self.assertEqual(events[1]["iteration"], 1)
        self.assertEqual(events[1]["step"], 2)
        self.assertEqual(events[1]["payload"],
                         {"name": "read_file", "path": "GOAL.md"})
        self.assertEqual(events[1]["created"], 101.5)

    def test_events_after_seq_pages(self):
        for i in range(5):
            self.sink.emit(1, "tick", None, {"i": i}, float(i))
        page = self.sink.events(after_seq=2)
        self.assertEqual([e["seq"] for e in page], [3, 4, 5])
        self.assertEqual([e["payload"]["i"] for e in page], [2, 3, 4])

    def test_iteration_rows_round_trip(self):
        self.sink.iteration_start(1, 10.0)
        self.sink.emit(1, "model_message", 1, {}, 11.0)
        self.sink.iteration_finish(1, "complete", 12.0, steps=3)
        self.sink.iteration_start(2, 13.0)
        self.sink.iteration_finish(2, "step_limit", 14.0, steps=6)

        rows = self.sink.iterations()
        self.assertEqual([r["number"] for r in rows], [1, 2])
        self.assertEqual(rows[0]["status"], "complete")
        self.assertEqual(rows[0]["started"], 10.0)
        self.assertEqual(rows[0]["finished"], 12.0)
        self.assertEqual(rows[0]["steps"], 3)
        self.assertEqual(rows[1]["status"], "step_limit")

    def test_reopening_sink_sees_previous_rows(self):
        self.sink.emit(1, "iteration_start", None, {}, 1.0)
        reopened = SqliteEventSink(self.db_path)
        self.assertEqual(len(reopened.events()), 1)
        reopened.emit(1, "complete", None, {}, 2.0)
        self.assertEqual(len(self.sink.events()), 2)

    def test_unicode_payload_round_trip(self):
        self.sink.emit(1, "note", None, {"text": "héllo — 世界"}, 1.0)
        event = self.sink.events()[0]
        self.assertEqual(event["payload"]["text"], "héllo — 世界")


class MemorySinkTest(unittest.TestCase):
    def test_memory_sink_records_events_and_iterations(self):
        sink = MemorySink()
        sink.iteration_start(1, 1.0)
        sink.emit(1, "model_message", 1, {"content": "hi"}, 2.0)
        sink.iteration_finish(1, "complete", 3.0, steps=1)

        self.assertEqual(sink.kinds(), ["model_message"])
        self.assertEqual(sink.find("model_message")["payload"]["content"], "hi")
        self.assertEqual(sink.iterations[0]["status"], "complete")
        self.assertEqual(sink.iterations[0]["steps"], 1)


if __name__ == "__main__":
    unittest.main()
