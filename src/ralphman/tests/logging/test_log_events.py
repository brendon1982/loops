#!/usr/bin/env python3
"""Tests for the canonical log-event wire model and its storage
adapters (:mod:`log_events`), plus endpoint-level shape assertions for
the two log surfaces:

* ``GET /api/board/cards/<id>/events`` (goal-DB adapter) —
  ``board_api/goal_db.py`` folds DB rows through
  ``log_events.canonical_event_row``;
* ``GET /api/runs/<id>/iterations/<n>`` (runs adapter) —
  ``goals_api.read_run_iteration`` folds JSONL lines through
  ``log_events.canonical_jsonl_event``.

Run with:  python -m unittest ralphman.tests.logging.test_log_events -v
"""

import json
import os
import shutil
import tempfile
import unittest

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# The tree root hosts the shared helper modules; the per-file
# discover run only puts this subfolder on sys.path.
from server_helpers import goals_api, paths  # noqa: F401
from board_api_helpers import BoardApiTestCase, _request  # noqa: F401

# The events package resolves once the helper modules have put the
# repo root and ralphman/ on sys.path (they carry the test-suite path
# setup).
from ralphman.events import log_events  # noqa: E402,F401

class FlatToolCallTest(unittest.TestCase):

    def test_openai_shaped_call_is_flattened(self):
        flat = log_events.flat_tool_call(
            {"id": "call_1_0", "type": "function",
             "function": {"name": "run_command",
                          "arguments": '{"command": "ls"}'}})
        self.assertEqual(flat, {"name": "run_command",
                                "arguments": '{"command": "ls"}'})

    def test_flat_call_with_dict_arguments_is_serialized(self):
        flat = log_events.flat_tool_call(
            {"name": "run_command", "arguments": {"command": "ls"}})
        self.assertEqual(flat, {"name": "run_command",
                                "arguments": '{"command": "ls"}'})

    def test_missing_arguments_defaults_to_empty_object(self):
        self.assertEqual(log_events.flat_tool_call({"name": "stop"}),
                         {"name": "stop", "arguments": "{}"})


class CanonicalEventRowTest(unittest.TestCase):
    """Goal-DB adapter: engine-named rows, JSON payload, seq/created."""

    def test_json_payload_is_parsed_and_calls_flattened(self):
        row = {
            "seq": 3, "iteration": 1, "kind": "model_message", "step": 1,
            "payload": json.dumps({
                "content": "Let me look.",
                "tool_calls": [{"function": {
                    "name": "run_command",
                    "arguments": '{"command": "ls"}'}}],
            }),
            "created": 100.0,
        }
        event = log_events.canonical_event_row(row)
        self.assertEqual(event, {
            "seq": 3, "run_id": None, "iteration": 1, "kind": "model_message",
            "step": 1,
            "payload": {
                "content": "Let me look.",
                "tool_calls": [{"name": "run_command",
                                "arguments": '{"command": "ls"}'}],
            },
            "created": 100.0,
        })

    def test_run_id_is_carried_through(self):
        row = {"seq": 7, "run_id": "abc123", "iteration": 2, "kind": "note",
               "step": None, "payload": "{}", "created": 103.0}
        event = log_events.canonical_event_row(row)
        self.assertEqual(event["run_id"], "abc123")

    def test_non_model_payloads_pass_through(self):
        row = {"seq": 4, "iteration": 1, "kind": "tool_result", "step": 2,
               "payload": json.dumps({"command": "ls", "exit_code": 0,
                                      "result": "ok"}),
               "created": 101.0}
        event = log_events.canonical_event_row(row)
        self.assertEqual(event["kind"], "tool_result")
        self.assertEqual(event["payload"],
                         {"command": "ls", "exit_code": 0, "result": "ok"})

    def test_unparseable_payload_is_carried_as_raw(self):
        row = {"seq": 5, "iteration": 1, "kind": "note", "step": None,
               "payload": "{not json", "created": 102.0}
        event = log_events.canonical_event_row(row)
        self.assertEqual(event["payload"], {"raw": "{not json"})

    def test_missing_payload_becomes_empty_dict(self):
        event = log_events.canonical_event_row(
            {"seq": 6, "iteration": 2, "kind": "stopped", "step": None,
             "payload": None, "created": None})
        self.assertEqual(event["payload"], {})
        self.assertIsNone(event["created"])


class CanonicalJsonlEventTest(unittest.TestCase):
    """Runs adapter: legacy JSONL naming folds into the canonical model."""

    def test_assistant_becomes_model_message_with_flat_calls(self):
        event = log_events.canonical_jsonl_event(
            {"event": "assistant", "iteration": 1, "step": 1,
             "content": "Let me look.",
             "tool_calls": [{"id": "c1", "type": "function",
                             "function": {"name": "run_command",
                                          "arguments": '{"command": "ls"}'}}],
             "usage": {"prompt_tokens": 10, "completion_tokens": 5,
                       "total_tokens": 15}},
            iteration=1)
        self.assertEqual(event, {
            "seq": None, "iteration": 1, "kind": "model_message", "step": 1,
            "payload": {
                "content": "Let me look.",
                "tool_calls": [{"name": "run_command",
                                "arguments": '{"command": "ls"}'}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5,
                          "total_tokens": 15},
            },
            "created": None,
        })

    def test_other_kinds_keep_their_name_with_payload_lifted(self):
        event = log_events.canonical_jsonl_event(
            {"event": "tool_result", "iteration": 1, "step": 2,
             "command": "ls", "exit_code": 0, "result": "ok"},
            iteration=1)
        self.assertEqual(event["kind"], "tool_result")
        self.assertEqual(event["payload"],
                         {"command": "ls", "exit_code": 0, "result": "ok"})
        self.assertIsNone(event["seq"])
        self.assertIsNone(event["created"])

    def test_iteration_falls_back_to_file_iteration(self):
        event = log_events.canonical_jsonl_event(
            {"event": "progress_phase", "phase": "updating"}, iteration=3)
        self.assertEqual(event["iteration"], 3)

    def test_parse_error_becomes_error_event_with_raw_line(self):
        event = log_events.canonical_jsonl_event(
            {"event": "parse_error", "line": "{broken json"}, iteration=2)
        self.assertEqual(event["kind"], "error")
        self.assertEqual(event["iteration"], 2)
        self.assertIn("{broken json", event["payload"]["error"])
        self.assertIsNone(event["seq"])
        self.assertIsNone(event["created"])


class ReadRunIterationCanonicalTest(unittest.TestCase):
    """Endpoint level: the runs endpoint ships canonical events."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self._orig_runs_dir = paths.RUNS_DIR
        paths.RUNS_DIR = os.path.join(self.tmpdir, ".ralph")
        os.makedirs(paths.RUNS_DIR)

    def tearDown(self):
        paths.RUNS_DIR = self._orig_runs_dir
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_iteration_events_are_canonical(self):
        run_dir = os.path.join(paths.RUNS_DIR, "20261216-000000-000000")
        os.makedirs(run_dir)
        lines = [
            {"event": "assistant", "step": 1, "content": "Let me look.",
             "tool_calls": [{"function": {"name": "run_command",
                                          "arguments": '{"command": "ls"}'}}]},
        ]
        with open(os.path.join(run_dir, "iter-01.jsonl"), "w",
                  encoding="utf-8") as fh:
            fh.write(json.dumps(lines[0]) + "\n")
            fh.write("{broken json\n")
        body = goals_api.read_run_iteration("20261216-000000-000000", 1)
        events = body["events"]
        self.assertEqual(events[0]["kind"], "model_message")
        self.assertEqual(events[0]["seq"], None)
        self.assertEqual(events[0]["created"], None)
        self.assertEqual(events[0]["payload"]["tool_calls"],
                         [{"name": "run_command",
                           "arguments": '{"command": "ls"}'}])
        self.assertEqual(events[1]["kind"], "error")
        self.assertIn("broken", events[1]["payload"]["error"])


class CardEventsCanonicalTest(BoardApiTestCase):
    """Endpoint level: the board events endpoint ships canonical rows."""

    def test_card_events_are_canonical(self):
        card = self._create_card()
        self._write_goal_events(card, [
            (1, "model_message", 1, {
                "content": "Let me look.",
                "tool_calls": [{"function": {"name": "run_command",
                                             "arguments": '{"command": "ls"}'}}],
            }),
        ])
        status, body = _request(
            self.base + "/api/board/cards/%s/events" % card["id"])
        self.assertEqual(status, 200)
        (event,) = body["events"]
        self.assertEqual(event["kind"], "model_message")
        self.assertEqual(event["iteration"], 1)
        self.assertEqual(event["step"], 1)
        self.assertIsNotNone(event["seq"])
        self.assertIsNotNone(event["created"])
        self.assertEqual(event["payload"]["tool_calls"],
                         [{"name": "run_command",
                           "arguments": '{"command": "ls"}'}])

    def test_card_events_carry_run_id(self):
        card = self._create_card()
        self._write_goal_events(
            card, [(1, "note", None, {"text": "hello"})], run_id="abc123")
        status, body = _request(
            self.base + "/api/board/cards/%s/events" % card["id"])
        self.assertEqual(status, 200)
        (event,) = body["events"]
        self.assertEqual(event["run_id"], "abc123")

    def test_card_events_legacy_rows_have_null_run_id(self):
        card = self._create_card()
        self._write_goal_events(card, [(1, "note", None, {"text": "old"})])
        status, body = _request(
            self.base + "/api/board/cards/%s/events" % card["id"])
        self.assertEqual(status, 200)
        (event,) = body["events"]
        self.assertIsNone(event["run_id"])


if __name__ == "__main__":
    unittest.main()
