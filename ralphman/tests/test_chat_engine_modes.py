#!/usr/bin/env python3
"""Turn phase-event tests: the engine's ``turn_status`` mode sequence
and the ``set_mode`` mirror seam, driven through a fake ``chat_fn``.

Covers the client's two-mode in-flight placeholder contract from the
engine side: "thinking" before every model call, "executing" per
executed call, and the ``set_mode`` callable mirroring each phase into
the caller's state (the production caller feeds it the turn manager, so
a chat opened mid-turn reads the current mode from its record).
Split out of ``test_turns.py`` (which keeps the turn manager's own
behaviour) so every module stays under the file-size limit.

Run with:  python -m unittest ralphman.tests.test_chat_engine_modes -v
"""

import os
import shutil
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

# Per-module guards (network + chat-store flush), installed below.
from shared import chat_store_guard, network_guard  # noqa: E402


def setUpModule():
    """Install both per-module guards (network + chat-store flush)."""
    network_guard.setUpModule()
    chat_store_guard.setUpModule()


def tearDownModule():
    """Uninstall both per-module guards; the store guard reports leaks."""
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()


import chat_engine  # noqa: E402
import turns  # noqa: E402
from db_template import ChatTemplateMixin  # noqa: E402

SETTINGS = {
    "model": "test-model",
    "baseUrl": "http://127.0.0.1:8080/v1",
    "commandTimeout": 30,
    "maxOutput": 102400,
}


def fake_chat_fn(responses):
    """Build a chat_fn that returns the given responses in order."""
    calls = {"count": 0}

    def chat_fn(base_url, api_key, model, messages, **kwargs):
        calls["count"] += 1
        return responses[min(calls["count"] - 1, len(responses) - 1)]

    return chat_fn, calls


class TurnPhaseModeTest(ChatTemplateMixin, unittest.TestCase):
    def setUp(self):
        # The mixin copies the pre-migrated template catalogue into
        # ``self.tmpdir`` and opens ``self.store`` over it.
        super().setUp()
        self.chat = self.store.create_chat("Phases")
        self.shell = ["sh", "-c"] if os.name != "nt" else ["cmd", "/c"]
        self.shell_kind = "posix" if os.name != "nt" else "cmd"
        self.manager = turns.TurnManager()

    def tearDown(self):
        self.manager.cancel_all()
        self.manager.wait_all(timeout=5)
        super().tearDown()

    def _body(self, turn, chat_fn, events_out, statuses_out=None,
              modes_out=None):
        def emit(event_type, payload):
            events_out.append(event_type)
            # The phase events are captured with their mode so a test
            # can assert the full sequence (see test_turn_status_*).
            if event_type == "turn_status" and statuses_out is not None:
                statuses_out.append(payload.get("mode"))

        def set_mode(mode):
            # The manager seam the production caller wires; captured
            # so a test can assert the exact sequence.
            if modes_out is not None:
                modes_out.append(mode)

        try:
            chat_engine.run_chat_turn(
                store=self.store,
                chat_id=self.chat["id"],
                user_text="hello",
                settings=SETTINGS,
                workspace=self.tmpdir,
                shell=self.shell,
                shell_kind=self.shell_kind,
                command_timeout=30,
                max_output=102400,
                chat_fn=chat_fn,
                emit=emit,
                set_mode=set_mode,
                should_cancel=turn.cancel.is_set,
            )
            turn.state = "completed"
        except chat_engine.TurnCancelled:
            turn.state = "cancelled"

    def test_turn_status_phase_sequence_for_tool_conversation(self):
        # A scripted model-call -> tool -> final-reply conversation:
        # "thinking" precedes every model call (turn start and the
        # post-tools round) and "executing" precedes each tool
        # execution at the batch seam. Each phase event fires exactly
        # at its transition, interleaved with the lifecycle sequence.
        responses = [
            {"content": "", "tool_calls": [{
                "id": "call1", "type": "function",
                "function": {"name": "write_file",
                             "arguments": '{"path": "p.txt", "content": "x"}'},
            }]},
            {"content": "done"},
        ]
        chat_fn, _ = fake_chat_fn(responses)
        events_out, statuses = [], []
        self.manager.start_turn(self.chat["id"], lambda t: self._body(
            t, chat_fn, events_out, statuses))
        self.manager.wait_all(timeout=5)
        self.assertEqual(events_out, [
            "turn_started", "message", "turn_status", "message",
            "turn_status", "message", "turn_status", "message",
            "turn_completed"])
        # thinking before the first call, executing at the tool's
        # dispatch site, thinking again before the post-tools round —
        # one event per transition, nothing duplicated.
        self.assertEqual(statuses, ["thinking", "executing", "thinking"])

    def test_turn_status_executing_fires_per_executed_call(self):
        # One model call batching two tool calls: one executing status
        # per EXECUTED call (the emit sits at each call's dispatch
        # site), interleaved with their results — the per-call
        # granularity mirrors the loop engine's goal_phase semantics.
        responses = [
            {"content": "", "tool_calls": [
                {"id": "call1", "type": "function",
                 "function": {"name": "write_file",
                              "arguments":
                                  '{"path": "a.txt", "content": "x"}'}},
                {"id": "call2", "type": "function",
                 "function": {"name": "write_file",
                              "arguments":
                                  '{"path": "b.txt", "content": "y"}'}},
            ]},
            {"content": "done"},
        ]
        chat_fn, _ = fake_chat_fn(responses)
        events_out, statuses = [], []
        self.manager.start_turn(self.chat["id"], lambda t: self._body(
            t, chat_fn, events_out, statuses))
        self.manager.wait_all(timeout=5)
        # thinking, then (executing, tool result) per call, then the
        # thinking for the post-tools round.
        self.assertEqual(statuses, ["thinking",
                                    "executing", "executing",
                                    "thinking"])

    def test_turn_status_payload_carries_chat_id_and_mode(self):
        chat_fn, _ = fake_chat_fn([{"content": "hi"}])
        payloads = []
        chat_engine.run_chat_turn(
            store=self.store,
            chat_id=self.chat["id"],
            user_text="hello again",
            settings=SETTINGS,
            workspace=self.tmpdir,
            shell=self.shell,
            shell_kind=self.shell_kind,
            command_timeout=30,
            max_output=102400,
            chat_fn=chat_fn,
            emit=lambda event_type, payload: payloads.append(
                (event_type, payload)),
        )
        phases = [p for t, p in payloads if t == "turn_status"]
        self.assertEqual([p["mode"] for p in phases], ["thinking"])
        self.assertTrue(all(p["chatId"] == self.chat["id"]
                            for p in phases))

    def test_blocked_duplicate_call_emits_no_executing_phase(self):
        call = {"id": None, "type": "function",
                "function": {"name": "write_file",
                             "arguments": '{"path": "b.txt", "content": "x"}'}}
        responses = [
            {"content": "", "tool_calls": [dict(call, id="call1")]},
            {"content": "", "tool_calls": [dict(call, id="call2")]},
            {"content": "", "tool_calls": [dict(call, id="call3")]},
            {"content": "done"},
        ]
        chat_fn, _ = fake_chat_fn(responses)
        events_out, statuses = [], []
        self.manager.start_turn(self.chat["id"], lambda t: self._body(
            t, chat_fn, events_out, statuses))
        self.manager.wait_all(timeout=5)
        # An executing status means the tool ACTUALLY EXECUTES (the
        # emit sits at the non-blocked dispatch site, mirroring the
        # loop engine's goal_phase semantics). With the ladder's
        # default thresholds (warn 2 / block 3) the first two
        # identical calls execute (each announcing thinking +
        # executing); the third is blocked before it runs and
        # announces thinking alone. The block injects a reflection
        # user message, so the final model call announces the last
        # thinking. The invariant: no blocked call ever carries an
        # executing label.
        self.assertEqual(statuses, ["thinking", "executing",
                                    "thinking", "executing",
                                    "thinking",
                                    "thinking"])
        self.assertIn("turn_completed", events_out)

    def test_context_stats_call_emits_no_executing_phase(self):
        # The stats call never executes (it is answered inline from
        # the turn's context state): no executing status for it --
        # only the thinking phases around its model calls. This
        # mirrors the loop side, where the stats path emits no
        # executing goal_phase either.
        from shared.context_stats import CONTEXT_WINDOW_STATS_TOOL_NAME
        responses = [
            {"content": "", "tool_calls": [{
                "id": "call1", "type": "function",
                "function": {"name": CONTEXT_WINDOW_STATS_TOOL_NAME,
                             "arguments": "{}"}}]},
            {"content": "done"},
        ]
        chat_fn, _ = fake_chat_fn(responses)
        events_out, statuses = [], []
        self.manager.start_turn(self.chat["id"], lambda t: self._body(
            t, chat_fn, events_out, statuses))
        self.manager.wait_all(timeout=5)
        self.assertEqual(statuses, ["thinking", "thinking"])
        self.assertIn("turn_completed", events_out)

    def test_set_mode_seam_mirrors_the_phase_sequence(self):
        # The set_mode seam fires with exactly the phase sequence the
        # turn_status events carry (thinking before every model call,
        # executing per executed call).
        responses = [
            {"content": "", "tool_calls": [{
                "id": "call1", "type": "function",
                "function": {"name": "write_file",
                             "arguments": '{"path": "p.txt", "content": "x"}'}},
            ]},
            {"content": "done"},
        ]
        chat_fn, _ = fake_chat_fn(responses)
        events_out, modes = [], []
        self.manager.start_turn(self.chat["id"], lambda t: self._body(
            t, chat_fn, events_out, modes_out=modes))
        self.manager.wait_all(timeout=5)
        self.assertEqual(modes, ["thinking", "executing", "thinking"])


if __name__ == "__main__":
    unittest.main()
