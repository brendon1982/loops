#!/usr/bin/env python3
"""Unit tests for the turn manager (ralphman/turns.py) and the engine's
event/cancellation instrumentation, driven through a fake ``chat_fn``.

Run with:  python -m unittest ralphman.tests.test_turns -v
"""

import os
import shutil
import sys
import tempfile
import threading
import time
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
from chats import ChatStore  # noqa: E402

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


class TurnManagerTest(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.store = ChatStore(os.path.join(self.tmpdir, "chats.db"))
        self.chat = self.store.create_chat("Turns")
        self.shell = ["sh", "-c"] if os.name != "nt" else ["cmd", "/c"]
        self.shell_kind = "posix" if os.name != "nt" else "cmd"
        self.manager = turns.TurnManager()

    def tearDown(self):
        self.manager.cancel_all()
        self.manager.wait_all(timeout=5)
        self.store.close()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _body(self, turn, chat_fn, events_out, statuses_out=None):
        def emit(event_type, payload):
            events_out.append(event_type)
            # The phase events are captured with their mode so a test
            # can assert the full sequence (see test_turn_status_*).
            if event_type == "turn_status" and statuses_out is not None:
                statuses_out.append(payload.get("mode"))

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
                should_cancel=turn.cancel.is_set,
            )
            turn.state = "completed"
        except chat_engine.TurnCancelled:
            turn.state = "cancelled"

    # -- happy path --------------------------------------------------------

    def test_event_ordering_for_plain_reply(self):
        chat_fn, _ = fake_chat_fn([{"content": "hi"}])
        events_out = []
        self.manager.start_turn(self.chat["id"], lambda t: self._body(
            t, chat_fn, events_out))
        self.manager.wait_all(timeout=5)
        # turn_started, user, thinking phase (the model call is in
        # flight), assistant, turn_completed.
        self.assertEqual(events_out, [
            "turn_started", "message", "turn_status", "message",
            "turn_completed"])
        turn = self.manager.get_turn(self.chat["id"])
        self.assertEqual(turn.state, "completed")

    def test_event_ordering_with_tool_call(self):
        responses = [
            {"content": "", "tool_calls": [{
                "id": "call1", "type": "function",
                "function": {"name": "write_file",
                             "arguments": '{"path": "n.txt", "content": "x"}'},
            }]},
            {"content": "done"},
        ]
        chat_fn, _ = fake_chat_fn(responses)
        events_out = []
        self.manager.start_turn(self.chat["id"], lambda t: self._body(
            t, chat_fn, events_out))
        self.manager.wait_all(timeout=5)
        # turn_started, user, thinking phase, assistant(tool_calls),
        # executing phase, tool result, thinking phase, final reply,
        # turn_completed.
        self.assertEqual(events_out, [
            "turn_started", "message", "turn_status", "message",
            "turn_status", "message", "turn_status", "message",
            "turn_completed"])

    # -- in-flight phase events (the client's two-mode placeholder) --------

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

    def test_message_events_carry_seq_and_chat_id(self):
        chat_fn, _ = fake_chat_fn([{"content": "hi"}])
        payloads = []
        self.manager.start_turn(self.chat["id"], lambda turn: chat_engine.run_chat_turn(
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
            emit=lambda event_type, payload: payloads.append(
                (event_type, payload)),
        ))
        self.manager.wait_all(timeout=5)
        messages = [p for t, p in payloads if t == "message"]
        self.assertEqual([m["role"] for m in messages], ["user", "assistant"])
        self.assertEqual([m["seq"] for m in messages], [1, 2])
        self.assertTrue(all(m["chatId"] == self.chat["id"] for m in messages))

    # -- cancellation -------------------------------------------------------

    def test_stop_cancels_between_steps(self):
        # The model "calls" a tool; the cancel flag is set while the first
        # model call is in flight, so the turn must stop before executing
        # the tool call.
        started = threading.Event()
        release = threading.Event()

        def chat_fn(base_url, api_key, model, messages, **kwargs):
            started.set()
            release.wait(timeout=5)
            return {"content": "", "tool_calls": [{
                "id": "call1", "type": "function",
                "function": {"name": "write_file",
                             "arguments": '{"path": "n.txt", "content": "x"}'},
            }]}

        events_out = []
        self.manager.start_turn(self.chat["id"], lambda t: self._body(
            t, chat_fn, events_out))
        self.assertTrue(started.wait(timeout=5))
        self.assertTrue(self.manager.stop_turn(self.chat["id"]))
        release.set()
        self.manager.wait_all(timeout=5)
        turn = self.manager.get_turn(self.chat["id"])
        self.assertEqual(turn.state, "cancelled")
        self.assertEqual(events_out[-1], "turn_cancelled")
        # The tool must not have run: no file was written.
        self.assertFalse(os.path.exists(os.path.join(self.tmpdir, "n.txt")))

    def test_stop_without_running_turn_returns_false(self):
        self.assertFalse(self.manager.stop_turn(self.chat["id"]))

    def test_double_send_raises_turn_busy(self):
        release = threading.Event()

        def chat_fn(base_url, api_key, model, messages, **kwargs):
            release.wait(timeout=5)
            return {"content": "done"}

        self.manager.start_turn(self.chat["id"], lambda t: self._body(
            t, chat_fn, []))
        with self.assertRaises(turns.TurnBusyError):
            self.manager.start_turn(self.chat["id"], lambda t: None)
        release.set()
        first = self.manager.get_turn(self.chat["id"])
        first.thread.join(timeout=5)
        self.assertEqual(first.state, "completed")
        # After the turn ends a new one may start.
        turn = self.manager.start_turn(
            self.chat["id"], lambda t: t.__setattr__("state", "completed"))
        turn.thread.join(timeout=5)
        self.assertEqual(turn.state, "completed")

    def test_worker_exception_marks_turn_error(self):
        def boom(*args, **kwargs):
            raise RuntimeError("model exploded")

        self.manager.start_turn(self.chat["id"], lambda t: self._body(
            t, boom, []))
        self.manager.wait_all(timeout=5)
        turn = self.manager.get_turn(self.chat["id"])
        self.assertEqual(turn.state, "error")
        self.assertIn("model exploded", turn.error)

    def test_worker_exception_calls_on_error(self):
        # An exception escaping run() must be reported via on_error so the
        # caller can publish a terminal event (turn_error) and the client
        # is never left waiting for one.
        def boom(*args, **kwargs):
            raise RuntimeError("worker exploded")

        errors = []
        self.manager.start_turn(
            self.chat["id"], lambda t: self._body(t, boom, []),
            on_error=lambda turn, message: errors.append((turn, message)))
        self.manager.wait_all(timeout=5)
        turn = self.manager.get_turn(self.chat["id"])
        self.assertEqual(turn.state, "error")
        self.assertEqual(len(errors), 1)
        self.assertIs(errors[0][0], turn)
        self.assertIn("worker exploded", errors[0][1])

    def test_worker_exception_without_on_error_is_safe(self):
        # on_error is optional: a worker exception must not crash the
        # thread when no publisher is supplied.
        def boom(*args, **kwargs):
            raise RuntimeError("worker exploded")

        self.manager.start_turn(self.chat["id"], lambda t: self._body(
            t, boom, []))
        self.manager.wait_all(timeout=5)
        turn = self.manager.get_turn(self.chat["id"])
        self.assertEqual(turn.state, "error")

    def test_successful_turn_does_not_call_on_error(self):
        chat_fn, _ = fake_chat_fn([{"content": "hi"}])
        errors = []
        self.manager.start_turn(
            self.chat["id"],
            lambda t: self._body(t, chat_fn, []),
            on_error=lambda turn, message: errors.append(message))
        self.manager.wait_all(timeout=5)
        self.assertEqual(errors, [])

    # -- swallowed failures are logged ------------------------------------

    def test_failing_completion_callback_is_logged(self):
        # A broken on_complete callback must not crash the worker, but
        # the failure is logged with the chat id.
        def boom_callback(chat_id, turn):
            raise RuntimeError("callback exploded")

        self.manager.on_complete(self.chat["id"], boom_callback)
        with self.assertLogs("ralphman.turns", level="WARNING") as logs:
            self.manager.start_turn(
                self.chat["id"],
                lambda t: t.__setattr__("state", "completed"))
            self.manager.wait_all(timeout=5)
        self.assertTrue(any("callback exploded" in line
                            or "callback failed" in line
                            for line in logs.output))

    def test_worker_crash_is_logged_with_traceback(self):
        # The worker keeps its state/error behavior, but the crash is
        # logged at ERROR with the full traceback.
        def boom(*args, **kwargs):
            raise RuntimeError("model exploded")

        with self.assertLogs("ralphman.turns", level="ERROR") as logs:
            self.manager.start_turn(self.chat["id"], lambda t: self._body(
                t, boom, []))
            self.manager.wait_all(timeout=5)
        turn = self.manager.get_turn(self.chat["id"])
        self.assertEqual(turn.state, "error")
        self.assertIn("model exploded", turn.error)
        self.assertTrue(any("crashed" in line for line in logs.output))

    def test_failing_on_error_publisher_is_logged(self):
        # A broken on_error publisher must not crash the worker, but
        # the failure is logged with the chat id.
        def boom(*args, **kwargs):
            raise RuntimeError("worker exploded")

        def bad_publisher(turn, message):
            raise RuntimeError("publisher exploded")

        with self.assertLogs("ralphman.turns", level="WARNING") as logs:
            self.manager.start_turn(
                self.chat["id"], lambda t: self._body(t, boom, []),
                on_error=bad_publisher)
            self.manager.wait_all(timeout=5)
        turn = self.manager.get_turn(self.chat["id"])
        self.assertEqual(turn.state, "error")
        self.assertTrue(any("publisher exploded" in line
                            or "on_error publisher failed" in line
                            for line in logs.output))

    def test_cancel_all_and_running_chats(self):
        release = threading.Event()

        def chat_fn(base_url, api_key, model, messages, **kwargs):
            release.wait(timeout=5)
            return {"content": "done"}

        self.manager.start_turn(self.chat["id"], lambda t: self._body(
            t, chat_fn, []))
        self.assertEqual(self.manager.running_chats(), [self.chat["id"]])
        self.assertTrue(self.manager.is_running(self.chat["id"]))
        self.manager.cancel_all()
        release.set()
        self.manager.wait_all(timeout=5)
        self.assertEqual(self.manager.running_chats(), [])


if __name__ == "__main__":
    unittest.main()
