#!/usr/bin/env python3
"""Unit tests for the turn manager (ralphman/chat_support/turns.py) and the engine's
event/cancellation instrumentation, driven through a fake ``chat_fn``.
The engine's phase-mode seam lives in ``test_chat_engine_modes.py``.

Run with:  python -m unittest ralphman.tests.test_turns -v
"""

import os
import shutil
import tempfile
import threading
import time
import unittest

# Shared test bootstrap: the sanctioned path setup (src/, repo root,
# and the test-tree root on sys.path). No per-file sys.path hacks.
from ralphman.testing import bootstrap  # noqa: F401

# Per-module guards (network + chat-store flush), installed below.
from ralphman.shared import chat_store_guard, network_guard


def setUpModule():
    """Install both per-module guards (network + chat-store flush)."""
    network_guard.setUpModule()
    chat_store_guard.setUpModule()


def tearDownModule():
    """Uninstall both per-module guards; the store guard reports leaks."""
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()


import ralphman.chat_engine
chat_engine = ralphman.chat_engine  # noqa: F811
from ralphman.chat_support import turns
from ralphman.chats import ChatStore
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

    def _body(self, turn, chat_fn, events_out, statuses_out=None,
              modes_out=None):
        def emit(event_type, payload):
            events_out.append(event_type)
            if event_type == "turn_status" and statuses_out is not None:
                statuses_out.append(payload.get("mode"))

        def set_mode(mode):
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

    # -- the turn's in-flight mode (the client's record seed) --------------

    def test_set_turn_mode_and_current_mode(self):
        # No turn running: the read answers the default.
        self.assertEqual(self.manager.current_mode(self.chat["id"]),
                         "thinking")
        # An unknown chat answers the default too.
        self.assertEqual(self.manager.current_mode("no-such-chat"),
                         "thinking")
        # A blocked (non-running) set never mutates the record.
        self.manager.set_turn_mode(self.chat["id"], "executing")
        # Set/read on a live turn: the write lands under the manager's
        # lock, the read reports it.
        release = threading.Event()

        def chat_fn(base_url, api_key, model, messages, **kwargs):
            release.wait(timeout=5)
            return {"content": "done"}

        self.manager.start_turn(self.chat["id"], lambda t: self._body(
            t, chat_fn, []))
        self.manager.set_turn_mode(self.chat["id"], "executing")
        self.assertEqual(self.manager.current_mode(self.chat["id"]),
                         "executing")
        self.manager.set_turn_mode(self.chat["id"], "thinking")
        self.assertEqual(self.manager.current_mode(self.chat["id"]),
                         "thinking")
        release.set()
        self.manager.wait_all(timeout=5)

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
