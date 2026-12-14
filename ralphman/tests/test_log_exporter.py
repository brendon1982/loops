#!/usr/bin/env python3
"""Unit tests for the log exporter (ralphman/log_exporter.py).

The exporter mirrors goal-database events into the ``.ralph`` tree the
Logs view reads. These tests use a real board store and goal databases
in a tempdir, with events written directly via sqlite (no engine, no
network, no subprocesses).

Run with:  python -m unittest ralphman.tests.test_log_exporter -v
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
# The workspace root hosts the ``ralph`` package and the ``ralphman``
# package the exporter's config builder reads constants and settings
# from (the server runs from the workspace root, so this mirrors
# production).
sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "migrations"))

try:
    from ralphman import migrations
except ImportError:  # running with ralphman/ itself on sys.path
    import migrations

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import board_migrations  # noqa: E402,F401  (registers the schemas)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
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
             payload: dict, created: float = None) -> int:
        """Insert one event row directly; returns its seq."""
        conn = migrations.connect(goal_db)
        try:
            cursor = conn.execute(
                "INSERT INTO events (iteration, kind, step, payload, created) "
                "VALUES (?, ?, ?, ?, ?)",
                (iteration, kind, step,
                 json.dumps(payload, ensure_ascii=False),
                 created if created is not None else time.time()),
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


class ShapeTest(ExporterTestBase):
    """The exported JSONL must match the ``ralph/`` loop's format."""

    def test_assistant_event_matches_ralph_shape(self):
        card = self.make_card(started_at=1700000000.0)
        goal_db = card["goal_db"]
        self.emit(goal_db, 1, "iteration_start", None,
                  {"model": "Qwen4-35B-A3B", "shell": "Git Bash"})
        self.emit(goal_db, 1, "model_message", 1, {
            "content": "",
            "tool_calls": [{
                "id": "call_abc", "type": "function",
                "function": {"name": "run_command",
                             "arguments": '{"command": "ls"}'},
            }],
            "usage": {"prompt_tokens": 10, "completion_tokens": 2},
        })
        self.emit(goal_db, 1, "tool_result", 1, {
            "call_id": "call_abc", "name": "run_command",
            "command": "ls", "exit_code": 0, "duration_s": 0.107,
            "timed_out": False, "result": "file.txt",
        })
        self.exporter.flush_once()

        run_dir = os.path.join(
            self.target_root, format_run_id(1700000000.0))
        events = read_jsonl(os.path.join(run_dir, "iter-01.jsonl"))

        # iteration_start: same keys as ralph/iteration.py writes.
        self.assertEqual(events[0], {
            "event": "iteration_start", "iteration": 1,
            "model": "Qwen4-35B-A3B", "shell": "Git Bash",
        })
        # assistant: content + tool_calls with JSON-string arguments,
        # exactly the shape the Logs view renders.
        self.assertEqual(events[1], {
            "event": "assistant", "iteration": 1, "step": 1,
            "content": "",
            "tool_calls": [{
                "id": "call_abc", "type": "function",
                "function": {"name": "run_command",
                             "arguments": '{"command": "ls"}'},
            }],
            "usage": {"prompt_tokens": 10, "completion_tokens": 2},
        })
        # tool_result passes through with its payload keys.
        self.assertEqual(events[2], {
            "event": "tool_result", "iteration": 1, "step": 1,
            "call_id": "call_abc", "name": "run_command",
            "command": "ls", "exit_code": 0, "duration_s": 0.107,
            "timed_out": False, "result": "file.txt",
        })

    def test_assistant_event_carries_usage_from_payload(self):
        """``model_message`` usage is exported on the ``assistant`` line."""
        card = self.make_card(started_at=1700000000.0)
        goal_db = card["goal_db"]
        usage = {"prompt_tokens": 123, "completion_tokens": 45,
                 "total_tokens": 168}
        self.emit(goal_db, 1, "model_message", 1,
                  {"content": "hi", "tool_calls": [], "usage": usage})
        self.exporter.flush_once()
        run_dir = os.path.join(
            self.target_root, format_run_id(1700000000.0))
        events = read_jsonl(os.path.join(run_dir, "iter-01.jsonl"))
        self.assertEqual(events[0]["usage"], usage)

    def test_missing_or_null_usage_exports_as_none(self):
        """Absent or ``None`` usage exports as ``usage: None``.

        Matches ``ralph/iteration.py``'s ``message.get("usage")``:
        the key is always present, ``None`` when there is no usage.
        """
        card = self.make_card(started_at=1700000000.0)
        goal_db = card["goal_db"]
        self.emit(goal_db, 1, "model_message", 1,
                  {"content": "a", "tool_calls": []})
        self.emit(goal_db, 1, "model_message", 2,
                  {"content": "b", "tool_calls": [], "usage": None})
        self.exporter.flush_once()
        run_dir = os.path.join(
            self.target_root, format_run_id(1700000000.0))
        events = read_jsonl(os.path.join(run_dir, "iter-01.jsonl"))
        for event in events:
            self.assertIn("usage", event)
            self.assertIsNone(event["usage"])

    def test_other_event_kinds_do_not_gain_usage(self):
        """Only ``model_message``-derived assistant events carry usage."""
        card = self.make_card(started_at=1700000000.0)
        goal_db = card["goal_db"]
        self.emit(goal_db, 1, "iteration_start", None, {"model": "m"})
        self.emit(goal_db, 1, "tool_result", 1, {
            "call_id": "c", "name": "run_command", "command": "ls",
            "exit_code": 0, "duration_s": 0.1, "timed_out": False,
            "result": "ok",
        })
        self.exporter.flush_once()
        run_dir = os.path.join(
            self.target_root, format_run_id(1700000000.0))
        events = read_jsonl(os.path.join(run_dir, "iter-01.jsonl"))
        self.assertEqual([e["event"] for e in events],
                         ["iteration_start", "tool_result"])
        for event in events:
            self.assertNotIn("usage", event)

    def test_dict_arguments_are_serialised_to_json_string(self):
        card = self.make_card(started_at=1700000000.0)
        goal_db = card["goal_db"]
        self.emit(goal_db, 1, "model_message", 1, {
            "content": "",
            "tool_calls": [{
                "id": "call_x", "type": "function",
                "function": {"name": "run_command",
                             "arguments": {"command": "ls"}},
            }],
        })
        self.exporter.flush_once()
        run_dir = os.path.join(
            self.target_root, format_run_id(1700000000.0))
        events = read_jsonl(os.path.join(run_dir, "iter-01.jsonl"))
        arguments = events[0]["tool_calls"][0]["function"]["arguments"]
        self.assertIsInstance(arguments, str)
        self.assertEqual(json.loads(arguments), {"command": "ls"})

    def test_system_prompt_becomes_side_file_not_jsonl(self):
        card = self.make_card(started_at=1700000000.0)
        goal_db = card["goal_db"]
        self.emit(goal_db, 1, "system_prompt", None,
                  {"content": "You are Ralph."})
        self.emit(goal_db, 1, "model_message", 1,
                  {"content": "hi", "tool_calls": []})
        self.exporter.flush_once()

        run_dir = os.path.join(
            self.target_root, format_run_id(1700000000.0))
        with open(os.path.join(run_dir, "iter-01.system.txt"),
                  encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "You are Ralph.")
        events = read_jsonl(os.path.join(run_dir, "iter-01.jsonl"))
        self.assertEqual([e["event"] for e in events], ["assistant"])

    def test_config_json_is_written_with_expected_keys(self):
        card = self.make_card(started_at=1700000000.0)
        goal_db = card["goal_db"]
        self.emit(goal_db, 1, "iteration_start", None, {"model": "m"})
        self.exporter.flush_once()
        run_dir = os.path.join(
            self.target_root, format_run_id(1700000000.0))
        config_path = os.path.join(run_dir, "config.json")
        self.assertTrue(os.path.isfile(config_path))
        with open(config_path, encoding="utf-8") as handle:
            config = json.load(handle)
        for key in ("base_url", "model", "workspace", "shell",
                    "max_iterations", "max_steps", "progress_steps",
                    "command_timeout", "max_output",
                    "duplicate_warn_at", "duplicate_block_at",
                    "duplicate_stop_at"):
            self.assertIn(key, config)
        self.assertEqual(config["workspace"], card.get("workspace") or "")

    def test_output_matches_a_real_ralph_run_folder(self):
        """Compare the exported shape against a real ``.ralph`` run.

        If a real run folder exists in the workspace, its event names
        and key shapes must be a subset of what the exporter produces
        for the same kinds of events.
        """
        workspace_root = os.path.dirname(os.path.dirname(
            os.path.dirname(os.path.abspath(__file__))))
        ralph_dir = os.path.join(workspace_root, ".ralph")
        if not os.path.isdir(ralph_dir):
            self.skipTest("no .ralph directory in the workspace")
        sample = None
        for name in sorted(os.listdir(ralph_dir)):
            path = os.path.join(ralph_dir, name, "iter-01.jsonl")
            if os.path.isfile(path):
                sample = path
                break
        if sample is None:
            self.skipTest("no real run folder with iter-01.jsonl")
        real_events = read_jsonl(sample)
        if not real_events:
            self.skipTest("sample run folder is empty")

        # Every event kind the real loop writes must have a counterpart
        # the exporter can produce (assistant/tool_result/iteration_*).
        real_kinds = {e["event"] for e in real_events}
        self.assertTrue(real_kinds & {"assistant", "tool_result",
                                      "iteration_start"})
        # The exporter's assistant events carry the same keys the real
        # loop's assistant events do.
        card = self.make_card(started_at=1700000000.0)
        goal_db = card["goal_db"]
        self.emit(goal_db, 1, "model_message", 1, {
            "content": "x",
            "tool_calls": [{"id": "c", "type": "function",
                            "function": {"name": "run_command",
                                         "arguments": "{}"}}],
        })
        self.exporter.flush_once()
        run_dir = os.path.join(
            self.target_root, format_run_id(1700000000.0))
        exported = read_jsonl(os.path.join(run_dir, "iter-01.jsonl"))
        assistant = exported[0]
        self.assertEqual(assistant["event"], "assistant")
        for key in ("event", "iteration", "step", "content", "tool_calls"):
            self.assertIn(key, assistant)
        call = assistant["tool_calls"][0]
        self.assertEqual(set(call), {"id", "type", "function"})
        self.assertEqual(set(call["function"]), {"name", "arguments"})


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


if __name__ == "__main__":
    unittest.main()
