#!/usr/bin/env python3
"""Unit tests for the log exporter (the ``ralphman.log_exporter`` package).

The exporter mirrors goal-database events into the ``.ralph`` tree the
Logs view reads. These tests use a real board store and goal databases
in a tempdir, with events written directly via sqlite (no engine, no
network, no subprocesses).

Run with:  python -m unittest ralphman.tests.logging.test_log_exporter -v
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))
# The workspace root hosts the ``ralph`` package and the ``ralphman``
# package the exporter's config builder reads constants and settings
# from (the server runs from the workspace root, so this mirrors
# production).
sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "..", "migrations"))

try:
    from ralphman import migrations
except ImportError:  # running with ralphman/ itself on sys.path
    import migrations

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import board_migrations  # noqa: E402,F401  (registers the schemas)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from db_template import BoardTemplateMixin  # noqa: E402
from log_exporter import LogExporter, format_run_id  # noqa: E402


def _fid(store):
    """Create a feature and return its id (every card needs a parent)."""
    return store.create_feature("Feature")["id"]



def read_jsonl(path: str) -> list[dict]:
    """Read a JSONL file into a list of dicts."""
    with open(path, encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


class ExporterTestBase(BoardTemplateMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.target_root = os.path.join(self.tmpdir, ".ralph")
        self.exporter = LogExporter(self.store, target_root=self.target_root)

    def make_card(self, title: str = "goal", started_at: float = None) -> dict:
        """Create a card and optionally stamp its ``started_at``."""
        card = self.store.create_card(title, column="todo", feature_id=_fid(self.store))
        if started_at is not None:
            with self.store._board() as conn:
                conn.execute(
                    "UPDATE cards SET started_at = ? WHERE id = ?",
                    (started_at, card["id"]),
                )
            card = self.store.get_card(card["id"])
        return card

    def emit(self, goal_db: str, iteration, kind: str, step,
             payload: dict, created: float = None,
             run_id: str = None) -> int:
        """Insert one event row directly; returns its seq."""
        conn = migrations.connect(goal_db)
        try:
            cursor = conn.execute(
                "INSERT INTO events (iteration, kind, step, payload, created, "
                "run_id) VALUES (?, ?, ?, ?, ?, ?)",
                (iteration, kind, step,
                 json.dumps(payload, ensure_ascii=False),
                 created if created is not None else time.time(),
                 run_id),
            )
            conn.commit()
            return cursor.lastrowid
        finally:
            conn.close()

    def last_seq(self, goal_db: str) -> int:
        conn = migrations.connect(goal_db)
        try:
            row = conn.execute(
                "SELECT last_seq FROM exported WHERE id = 1").fetchone()
            return row[0] if row else 0
        finally:
            conn.close()

    def reset_last_seq(self, goal_db: str, value: int = 0) -> None:
        """Simulate a crash: rewind the high-water mark."""
        conn = migrations.connect(goal_db)
        try:
            conn.execute(
                "UPDATE exported SET last_seq = ? WHERE id = 1", (value,))
            conn.commit()
        finally:
            conn.close()


class FlushTest(ExporterTestBase):
    def test_events_past_high_water_mark_are_appended(self):
        card = self.make_card(started_at=1700000000.0)
        goal_db = card["goal_db"]
        self.emit(goal_db, 1, "iteration_start", None,
                  {"model": "m", "shell": "Git Bash"})
        self.emit(goal_db, 1, "model_message", 1, {
            "content": "hello",
            "tool_calls": [{
                "id": "call_1", "type": "function",
                "function": {"name": "run_command",
                             "arguments": '{"command": "ls"}'},
            }],
        })
        self.emit(goal_db, 1, "tool_result", 1, {
            "call_id": "call_1", "name": "run_command",
            "command": "ls", "exit_code": 0, "duration_s": 0.1,
            "timed_out": False, "result": "ok",
        })

        exported = self.exporter.flush_once()
        self.assertEqual(exported, 3)

        run_dir = os.path.join(
            self.target_root, format_run_id(1700000000.0))
        events = read_jsonl(os.path.join(run_dir, "iter-01.jsonl"))
        self.assertEqual([e["event"] for e in events],
                         ["iteration_start", "assistant", "tool_result"])
        self.assertEqual(self.last_seq(goal_db), 3)

    def test_already_exported_events_are_not_duplicated(self):
        card = self.make_card(started_at=1700000000.0)
        goal_db = card["goal_db"]
        self.emit(goal_db, 1, "iteration_start", None, {"model": "m"})
        self.assertEqual(self.exporter.flush_once(), 1)

        # A second pass with no new events exports nothing and changes
        # nothing on disk.
        self.assertEqual(self.exporter.flush_once(), 0)
        run_dir = os.path.join(
            self.target_root, format_run_id(1700000000.0))
        self.assertEqual(len(read_jsonl(
            os.path.join(run_dir, "iter-01.jsonl"))), 1)

        # New events append after the existing ones.
        self.emit(goal_db, 1, "model_message", 1,
                  {"content": "hi", "tool_calls": []})
        self.assertEqual(self.exporter.flush_once(), 1)
        events = read_jsonl(os.path.join(run_dir, "iter-01.jsonl"))
        self.assertEqual([e["event"] for e in events],
                         ["iteration_start", "assistant"])
        self.assertEqual(self.last_seq(goal_db), 2)

    def test_events_never_written_back_to_events_table(self):
        card = self.make_card(started_at=1700000000.0)
        goal_db = card["goal_db"]
        self.emit(goal_db, 1, "iteration_start", None, {"model": "m"})
        self.exporter.flush_once()
        conn = migrations.connect(goal_db)
        try:
            count = conn.execute(
                "SELECT COUNT(*) FROM events").fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(count, 1)

    def test_iteration_less_events_go_to_iter_00(self):
        card = self.make_card(started_at=1700000000.0)
        goal_db = card["goal_db"]
        self.emit(goal_db, 0, "error", None, {"error": "boom"})
        self.exporter.flush_once()
        run_dir = os.path.join(
            self.target_root, format_run_id(1700000000.0))
        events = read_jsonl(os.path.join(run_dir, "iter-00.jsonl"))
        self.assertEqual(events, [{"event": "error", "iteration": 0,
                                   "error": "boom"}])

    def test_cards_without_goal_db_or_events_are_skipped(self):
        # No cards at all: flush is a no-op and creates nothing.
        self.assertEqual(self.exporter.flush_once(), 0)
        self.assertFalse(os.path.isdir(self.target_root))


class CrashSafetyTest(ExporterTestBase):
    def test_reset_high_water_mark_re_exports_safely(self):
        """Simulate a crash between the file append and the mark update.

        The events were already appended to the JSONL file but the mark
        still points at the old seq; the next pass re-exports them. The
        exporter's contract is that events are never lost — duplicates
        in the archive are the accepted cost of a mid-append crash.
        """
        card = self.make_card(started_at=1700000000.0)
        goal_db = card["goal_db"]
        self.emit(goal_db, 1, "iteration_start", None, {"model": "m"})
        self.emit(goal_db, 1, "model_message", 1,
                  {"content": "hi", "tool_calls": []})
        self.assertEqual(self.exporter.flush_once(), 2)

        run_dir = os.path.join(
            self.target_root, format_run_id(1700000000.0))
        path = os.path.join(run_dir, "iter-01.jsonl")
        before = read_jsonl(path)
        self.assertEqual(len(before), 2)

        # Crash: the mark rewinds to before the second event.
        self.reset_last_seq(goal_db, 1)
        self.assertEqual(self.exporter.flush_once(), 1)

        after = read_jsonl(path)
        # Nothing was lost: every event from the first pass is still
        # present, and the re-exported event is appended (the accepted
        # duplicate cost of a mid-append crash).
        self.assertEqual(after[:2], before)
        self.assertEqual(len(after), 3)
        self.assertEqual(after[2]["event"], "assistant")
        self.assertEqual(self.last_seq(goal_db), 2)

    def test_crash_before_any_flush_re_exports_everything(self):
        card = self.make_card(started_at=1700000000.0)
        goal_db = card["goal_db"]
        for index in range(3):
            self.emit(goal_db, 1, "model_message", index + 1,
                      {"content": "c%d" % index, "tool_calls": []})
        # Crash before the first flush ever ran: mark is still 0.
        self.assertEqual(self.exporter.flush_once(), 3)
        run_dir = os.path.join(
            self.target_root, format_run_id(1700000000.0))
        events = read_jsonl(os.path.join(run_dir, "iter-01.jsonl"))
        self.assertEqual([e["content"] for e in events],
                         ["c0", "c1", "c2"])
        self.assertEqual(self.last_seq(goal_db), 3)


class LifecycleTest(ExporterTestBase):
    def test_start_and_stop_runs_a_thread_and_final_flushes(self):
        card = self.make_card(started_at=1700000000.0)
        goal_db = card["goal_db"]
        self.emit(goal_db, 1, "iteration_start", None, {"model": "m"})
        exporter = LogExporter(self.store, target_root=self.target_root,
                               poll_interval=0.01)
        exporter.start()
        try:
            self.assertTrue(exporter.is_running)
            deadline = time.time() + 5.0
            while time.time() < deadline and self.last_seq(goal_db) == 0:
                time.sleep(0.01)
            self.assertEqual(self.last_seq(goal_db), 1)
        finally:
            exporter.stop()
        self.assertFalse(exporter.is_running)

    def test_stop_without_start_is_safe(self):
        exporter = LogExporter(self.store, target_root=self.target_root)
        exporter.stop()  # must not raise
        self.assertFalse(exporter.is_running)

    def test_stop_final_flush_exports_pending_events(self):
        card = self.make_card(started_at=1700000000.0)
        goal_db = card["goal_db"]
        exporter = LogExporter(self.store, target_root=self.target_root,
                               poll_interval=0.01)
        self.emit(goal_db, 1, "iteration_start", None, {"model": "m"})
        exporter.stop()  # never started: the final flush still runs
        self.assertEqual(self.last_seq(goal_db), 1)


class RunIdGroupingTest(ExporterTestBase):
    """Exported folders carry the run identity from the events.

    The engine stamps a ``run_id`` on every event; the exporter groups
    pending events by that id so one folder holds one run's events, and
    names the folder ``<timestamp>--<run-id>`` (see ``format_run_folder``).
    """

    def test_run_id_events_export_into_a_run_suffixed_folder(self):
        card = self.make_card(started_at=1700000000.0)
        goal_db = card["goal_db"]
        self.emit(goal_db, 1, "iteration_start", None, {"model": "m"},
                  run_id="abc123")
        self.emit(goal_db, 1, "model_message", 1,
                  {"content": "hi", "tool_calls": []}, run_id="abc123")
        self.exporter.flush_once()

        folders = sorted(os.listdir(self.target_root))
        self.assertEqual(folders, [format_run_id(1700000000.0) + "--abc123"])
        events = read_jsonl(os.path.join(
            self.target_root, folders[0], "iter-01.jsonl"))
        self.assertEqual([e["event"] for e in events],
                         ["iteration_start", "assistant"])

    def test_config_json_carries_the_run_id(self):
        card = self.make_card(started_at=1700000000.0)
        goal_db = card["goal_db"]
        self.emit(goal_db, 1, "iteration_start", None, {"model": "m"},
                  run_id="abc123")
        self.exporter.flush_once()
        config_path = os.path.join(
            self.target_root, format_run_id(1700000000.0) + "--abc123",
            "config.json")
        with open(config_path, encoding="utf-8") as handle:
            config = json.load(handle)
        self.assertEqual(config["run_id"], "abc123")

    def test_two_runs_export_into_two_folders(self):
        card = self.make_card(started_at=1700000000.0)
        goal_db = card["goal_db"]
        # Run 1 events, then a retry (run 2) redoing iteration numbers.
        self.emit(goal_db, 1, "iteration_start", None, {"model": "m"},
                  run_id="run-one")
        self.emit(goal_db, 1, "model_message", 1,
                  {"content": "first run", "tool_calls": []},
                  run_id="run-one")
        self.assertEqual(self.exporter.flush_once(), 2)
        self.emit(goal_db, 1, "iteration_start", None, {"model": "m"},
                  run_id="run-two")
        self.emit(goal_db, 1, "model_message", 1,
                  {"content": "second run", "tool_calls": []},
                  run_id="run-two")
        self.assertEqual(self.exporter.flush_once(), 2)

        folders = sorted(os.listdir(self.target_root))
        self.assertEqual(folders,
                         [format_run_id(1700000000.0) + "--run-one",
                          format_run_id(1700000000.0) + "--run-two"])
        # Each folder's iteration numbering is per-run: the retry's
        # iteration 1 lands in its own folder's iter-01.jsonl. Exported
        # lines are flattened (``content`` is top-level, no ``payload``).
        first = read_jsonl(os.path.join(
            self.target_root, folders[0], "iter-01.jsonl"))
        second = read_jsonl(os.path.join(
            self.target_root, folders[1], "iter-01.jsonl"))
        self.assertEqual([e.get("content") for e in first
                          if e["event"] == "assistant"], ["first run"])
        self.assertEqual([e.get("content") for e in second
                          if e["event"] == "assistant"], ["second run"])
        # The high-water mark stays seq-based and monotonic.
        self.assertEqual(self.last_seq(goal_db), 4)

    def test_late_flushed_events_join_their_own_run_folder(self):
        """A flush spanning a retry writes both runs' folders correctly.

        The retry's events are exported first (seq 2, 3); the previous
        run's late event (seq 1) is re-exported afterwards (crash rewind)
        and must land in the FIRST run's folder, not the retry's.
        """
        card = self.make_card(started_at=1700000000.0)
        goal_db = card["goal_db"]
        self.emit(goal_db, 1, "model_message", 1,
                  {"content": "late event", "tool_calls": []},
                  run_id="run-one")
        self.emit(goal_db, 1, "model_message", 1,
                  {"content": "retry a", "tool_calls": []},
                  run_id="run-two")
        self.emit(goal_db, 1, "model_message", 2,
                  {"content": "retry b", "tool_calls": []},
                  run_id="run-two")
        # Crash: only the retry's events got flushed.
        conn = migrations.connect(goal_db)
        try:
            conn.execute(
                "INSERT INTO exported (id, last_seq) VALUES (1, 1)")
            conn.commit()
        finally:
            conn.close()
        # The first pass sees only the retry's events (seq 2-3); the
        # mark sits at 1.
        exported = self.exporter.flush_once()
        # (last_seq was pre-set to 1, so seq 1 is NOT pending here; the
        # flush exports only the retry's two events.)
        self.assertEqual(exported, 2)
        def message_of(entry):
            return entry.get("content")

        second = read_jsonl(os.path.join(
            self.target_root, format_run_id(1700000000.0) + "--run-two",
            "iter-01.jsonl"))
        self.assertEqual([message_of(e) for e in second],
                         ["retry a", "retry b"])
        # Now rewind the mark fully and re-export: the late seq-1 event
        # must join run-one's folder, not run-two's.
        self.reset_last_seq(goal_db, 0)
        exported = self.exporter.flush_once()
        self.assertEqual(exported, 3)

        first = read_jsonl(os.path.join(
            self.target_root, format_run_id(1700000000.0) + "--run-one",
            "iter-01.jsonl"))
        self.assertEqual([message_of(e) for e in first], ["late event"])
        # run-two's folder gained the re-exported events (appended):
        # nothing was lost.
        second_after = read_jsonl(os.path.join(
            self.target_root, format_run_id(1700000000.0) + "--run-two",
            "iter-01.jsonl"))
        self.assertEqual([message_of(e) for e in second_after],
                         ["retry a", "retry b", "retry a", "retry b"])

    def test_events_without_run_id_use_the_legacy_folder(self):
        card = self.make_card(started_at=1700000000.0)
        goal_db = card["goal_db"]
        self.emit(goal_db, 1, "iteration_start", None, {"model": "m"})
        self.emit(goal_db, 1, "model_message", 1,
                  {"content": "hi", "tool_calls": []}, run_id="abc123")
        self.exporter.flush_once()
        folders = sorted(os.listdir(self.target_root))
        # The unattributed event keeps the bare-timestamp folder (the
        # legacy shape); the attributed event gets its own suffixed one.
        self.assertEqual(folders,
                         [format_run_id(1700000000.0),
                          format_run_id(1700000000.0) + "--abc123"])
        legacy = read_jsonl(os.path.join(
            self.target_root, format_run_id(1700000000.0),
            "iter-01.jsonl"))
        self.assertEqual([e["event"] for e in legacy], ["iteration_start"])


if __name__ == "__main__":
    unittest.main()
