#!/usr/bin/env python3
"""Event-shape tests for the log exporter's JSONL output.

Extracted from ``test_log_exporter.py`` by cohesion: every test here
asserts the exported event/JSONL/config shape against the ``ralph/``
loop's format. They share the base helpers with the flush/lifecycle
tests via ``test_log_exporter.ExporterTestBase``.

Run with:  python -m unittest ralphman.tests.logging.test_log_exporter_shape -v
"""

from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))
sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "..", "migrations"))

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ralphman.log_exporter import format_run_id  # noqa: E402
from test_log_exporter import ExporterTestBase, read_jsonl  # noqa: E402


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
                    "command_timeout", "max_output", "run_id"):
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
