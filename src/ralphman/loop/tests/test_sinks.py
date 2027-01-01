"""SqliteEventSink tests: rows round-trip through the goal database.

Run with:  python -m unittest ralphman.loop.tests.test_sinks -v
"""

from __future__ import annotations

import logging
import os
import shutil
import sqlite3
import tempfile
import unittest
import unittest.mock  # noqa: F401


from ralphman.loop.sinks import MemorySink, SqliteEventSink  # noqa: E402
from tools.support.test_db import inspect_connect  # noqa: E402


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
        self.sink.emit("r1", 1, "iteration_start", None, {"model": "m"}, 100.0)
        self.sink.emit("r1", 1, "tool_call", 2,
                       {"name": "read_file", "path": "GOAL.md"}, 101.5)
        self.sink.emit("r1", 2, "complete", 1, {"content": "done"}, 102.0)

        events = self.sink.events()
        self.assertEqual([e["kind"] for e in events],
                         ["iteration_start", "tool_call", "complete"])
        self.assertEqual([e["seq"] for e in events], [1, 2, 3])
        self.assertEqual(events[1]["iteration"], 1)
        self.assertEqual(events[1]["step"], 2)
        self.assertEqual(events[1]["payload"],
                         {"name": "read_file", "path": "GOAL.md"})
        self.assertEqual(events[1]["created"], 101.5)
        self.assertEqual([e["run_id"] for e in events], ["r1", "r1", "r1"])

    def test_events_after_seq_pages(self):
        for i in range(5):
            self.sink.emit("r1", 1, "tick", None, {"i": i}, float(i))
        page = self.sink.events(after_seq=2)
        self.assertEqual([e["seq"] for e in page], [3, 4, 5])
        self.assertEqual([e["payload"]["i"] for e in page], [2, 3, 4])

    def test_iteration_rows_round_trip(self):
        self.sink.iteration_start("r1", 1, 10.0)
        self.sink.emit("r1", 1, "model_message", 1, {}, 11.0)
        self.sink.iteration_finish("r1", 1, "complete", 12.0, steps=3)
        self.sink.iteration_start("r1", 2, 13.0)
        self.sink.iteration_finish("r1", 2, "step_limit", 14.0, steps=6)

        rows = self.sink.iterations()
        self.assertEqual([r["number"] for r in rows], [1, 2])
        self.assertEqual([r["run_id"] for r in rows], ["r1", "r1"])
        self.assertEqual(rows[0]["status"], "complete")
        self.assertEqual(rows[0]["started"], 10.0)
        self.assertEqual(rows[0]["finished"], 12.0)
        self.assertEqual(rows[0]["steps"], 3)
        self.assertEqual(rows[1]["status"], "step_limit")

    def test_reopening_sink_sees_previous_rows(self):
        self.sink.emit("r1", 1, "iteration_start", None, {}, 1.0)
        reopened = SqliteEventSink(self.db_path)
        self.assertEqual(len(reopened.events()), 1)
        reopened.emit("r1", 1, "complete", None, {}, 2.0)
        self.assertEqual(len(self.sink.events()), 2)

    def test_unicode_payload_round_trip(self):
        self.sink.emit("r1", 1, "note", None, {"text": "héllo — 世界"}, 1.0)
        event = self.sink.events()[0]
        self.assertEqual(event["payload"]["text"], "héllo — 世界")

    def test_two_runs_keep_distinct_iteration_rows(self):
        # The overwrite bug, proven fixed at the data layer: run 1 and
        # run 2 of the same goal both redo iteration 1, but run 1's row
        # must survive run 2's writes (the old INSERT-OR-REPLACE on
        # ``number`` alone destroyed it).
        self.sink.iteration_start("run-a", 1, 10.0)
        self.sink.iteration_finish("run-a", 1, "failed", 12.0, steps=2)

        self.sink.iteration_start("run-b", 1, 20.0)
        self.sink.emit("run-b", 1, "model_message", 1, {"content": "hi"},
                       21.0)
        self.sink.iteration_finish("run-b", 1, "complete", 22.0, steps=3)

        rows = self.sink.iterations()
        self.assertEqual([(r["run_id"], r["number"]) for r in rows],
                         [("run-a", 1), ("run-b", 1)])
        by_run = {r["run_id"]: r for r in rows}
        self.assertEqual(by_run["run-a"]["status"], "failed")
        self.assertEqual(by_run["run-a"]["steps"], 2)
        self.assertEqual(by_run["run-b"]["status"], "complete")
        self.assertEqual(by_run["run-b"]["steps"], 3)

        events = self.sink.events()
        self.assertEqual([e["run_id"] for e in events], ["run-b"])

    def test_primary_key_is_run_and_number(self):
        # Re-inserting the same (run_id, number) pair must fail: the
        # composite primary key enforces the identity, not just the
        # write path. The same number under a different run_id must
        # *not* fail — that is the whole point of the re-key.
        self.sink.iteration_start("run-a", 1, 10.0)
        self.sink.iteration_start("run-b", 1, 11.0)
        with self.assertRaises(sqlite3.IntegrityError):
            self.sink.iteration_start("run-a", 1, 12.0)

    def test_iteration_finish_without_start_row_logs_warning(self):
        # A finish whose (run_id, number) has no start row matches zero
        # rows: the finish is a no-op (nothing written) and the drop is
        # logged at warning — never raised (logging never changes
        # control flow).
        with self.assertLogs("ralphman.loop.sinks", level="WARNING") as cap:
            self.sink.iteration_finish("ghost-run", 7, "complete", 12.0,
                                       steps=3)
        self.assertIn("run_id=ghost-run", cap.output[0])
        self.assertIn("number=7", cap.output[0])
        # No row was created or modified: the iterations table is empty.
        self.assertEqual(self.sink.iterations(), [])

    def test_failed_write_with_failed_rollback_logs_and_reraises(self):
        # When the failing write's ROLLBACK also fails, the original
        # exception still propagates and the rollback failure is logged
        # at warning (never swallowed silently).
        class _BrokenConn:
            def __init__(self, inner):
                self._inner = inner

            def __getattr__(self, name):
                return getattr(self._inner, name)

            def execute(self, sql, *args):
                if sql == "ROLLBACK":
                    raise sqlite3.OperationalError("rollback exploded")
                return self._inner.execute(sql, *args)

        real_connect = sqlite3.connect

        def fake_connect(path, *args, **kwargs):
            return _BrokenConn(real_connect(path, *args, **kwargs))

        # A write into a table that does not exist fails inside the
        # open transaction (every real table column is nullable, so a
        # schema-valid statement cannot fail mid-transaction); the
        # rollback branch is what is under test.
        stmt = [("SELECT * FROM no_such_table", ())]
        with unittest.mock.patch.object(sqlite3, "connect", fake_connect):
            with self.assertLogs("ralphman.loop.sinks",
                                 level="WARNING") as cap:
                with self.assertRaises(sqlite3.OperationalError):
                    self.sink._write(stmt)
        rollback_logs = [r for r in cap.records
                         if "rollback failed" in r.getMessage()]
        self.assertEqual(len(rollback_logs), 1)
        self.assertIsNotNone(rollback_logs[0].exc_info)


class MemorySinkTest(unittest.TestCase):
    def test_memory_sink_records_events_and_iterations(self):
        sink = MemorySink()
        sink.iteration_start("r1", 1, 1.0)
        sink.emit("r1", 1, "model_message", 1, {"content": "hi"}, 2.0)
        sink.iteration_finish("r1", 1, "complete", 3.0, steps=1)

        self.assertEqual(sink.kinds(), ["model_message"])
        self.assertEqual(sink.find("model_message")["payload"]["content"], "hi")
        self.assertEqual(sink.iterations[0]["status"], "complete")
        self.assertEqual(sink.iterations[0]["steps"], 1)
        self.assertEqual(sink.events[0]["run_id"], "r1")

    def test_two_runs_keep_distinct_iteration_rows(self):
        # Mirrors the SQLite sink's two-run proof: the memory sink is
        # keyed on (run_id, number), so a retry's rows never clobber
        # the earlier run's.
        sink = MemorySink()
        sink.iteration_start("run-a", 1, 10.0)
        sink.iteration_finish("run-a", 1, "failed", 12.0, steps=2)
        sink.iteration_start("run-b", 1, 20.0)
        sink.emit("run-b", 1, "model_message", 1, {}, 21.0)
        sink.iteration_finish("run-b", 1, "complete", 22.0, steps=3)

        self.assertEqual([(r["run_id"], r["number"]) for r in sink.iterations],
                         [("run-a", 1), ("run-b", 1)])
        by_run = {r["run_id"]: r for r in sink.iterations}
        self.assertEqual(by_run["run-a"]["status"], "failed")
        self.assertEqual(by_run["run-b"]["status"], "complete")
        self.assertEqual([e["run_id"] for e in sink.events], ["run-b"])

    def test_finish_without_start_row_is_noop_like_sqlite(self):
        # Aligned with the SQLite sink: a finish without a matching
        # start row is a no-op (no row appended) and is logged at
        # warning — the memory sink reproduces the SQLite drop path.
        sink = MemorySink()
        with self.assertLogs("ralphman.loop.sinks", level="WARNING") as cap:
            sink.iteration_finish("ghost-run", 7, "complete", 12.0,
                                  steps=3)
        self.assertIn("run_id=ghost-run", cap.output[0])
        self.assertEqual(sink.iterations, [])


if __name__ == "__main__":
    unittest.main()
