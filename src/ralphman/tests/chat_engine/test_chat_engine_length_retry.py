#!/usr/bin/env python3
"""Bounded retries on token-cap truncation in the chat turn loop.

A model response with ``finish_reason == "length"`` and no tool calls
is nudged back to the model (bounded by ``LENGTH_RETRY_MAX``) instead
of ending the turn with the truncated text; a truncated reply whose
tool calls came through logs the warning but proceeds. ``stop`` and
missing finish reasons are untouched.

Run with:  python -m unittest ralphman.tests.chat_engine.test_chat_engine_length_retry -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Per-module guards (network + chat-store flush), installed below.
from ralphman.shared import chat_store_guard, network_guard  # noqa: E402


def setUpModule():
    """Install both per-module guards (network + chat-store flush)."""
    network_guard.setUpModule()
    chat_store_guard.setUpModule()


def tearDownModule():
    """Uninstall both per-module guards; the store guard reports leaks."""
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()

import logging  # noqa: E402
import unittest.mock  # noqa: E402

from chat_engine.length_retry import (  # noqa: E402
    LENGTH_RETRY_MAX,
    length_retry_text,
)
from chat_engine_helpers import (  # noqa: E402
    ChatEngineTestCase,
    fake_chat_fn,
)

_LENGTH_RETRY_LOGGER = "ralphman.chat_engine.length_retry"


class LengthRetryTurnTest(ChatEngineTestCase):

    def setUp(self):
        super().setUp()
        # Capture the truncation warnings: the engine's turn may run on
        # a worker thread, so the handler records into a list instead
        # of relying on unittest's thread-local capture.
        self._cap_warnings = []

        def _record(record):
            self._cap_warnings.append(record.getMessage())

        self._cap_handler = logging.Handler(level=logging.WARNING)
        self._cap_handler.emit = _record
        logging.getLogger(_LENGTH_RETRY_LOGGER).addHandler(self._cap_handler)

    def tearDown(self):
        logging.getLogger(_LENGTH_RETRY_LOGGER).removeHandler(
            self._cap_handler)
        super().tearDown()

    def _warn_lines(self):
        return list(self._cap_warnings)

    def test_truncated_text_reply_is_nudged_and_retried(self):
        responses = [
            {"content": "partial", "finish_reason": "length"},
            {"content": "done"},
        ]
        chat_fn, calls = fake_chat_fn(responses)
        result = self._turn(chat_fn, max_tokens=256)
        self.assertEqual(result["reply"], "done")
        self.assertEqual(calls["count"], 2)
        # The second call's view carries the nudge as a user message
        # after the truncated assistant content.
        second_call_messages = calls["all_messages"][1]
        self.assertEqual(
            [m["role"] for m in second_call_messages[-2:]],
            ["assistant", "user"])
        self.assertEqual(second_call_messages[-2]["content"], "partial")
        self.assertEqual(second_call_messages[-1]["content"],
                         length_retry_text())
        # Both the truncated reply and the nudge are persisted.
        roles = [m["role"] for m in self.store.list_messages(self.chat["id"])]
        self.assertEqual(roles, ["user", "assistant", "user", "assistant"])

    def test_persistent_truncation_is_bounded(self):
        # fake_chat_fn repeats the last response: every reply truncates.
        chat_fn, calls = fake_chat_fn(
            [{"content": "trunc", "finish_reason": "length"}])
        result = self._turn(chat_fn, max_tokens=128)
        self.assertEqual(calls["count"], 1 + LENGTH_RETRY_MAX)
        self.assertEqual(result["reply"], "trunc")
        # Exactly LENGTH_RETRY_MAX nudges in the stored transcript.
        nudges = [m for m in self.store.list_messages(self.chat["id"])
                  if m["content"] == length_retry_text()]
        self.assertEqual(len(nudges), LENGTH_RETRY_MAX)
        # Every truncated reply is warned about (one per model call).
        self.assertEqual(len(self._warn_lines()), 1 + LENGTH_RETRY_MAX)

    def test_stop_finish_reason_is_unchanged(self):
        chat_fn, calls = fake_chat_fn(
            [{"content": "ok", "finish_reason": "stop"}])
        result = self._turn(chat_fn)
        self.assertEqual(result["reply"], "ok")
        self.assertEqual(calls["count"], 1)

    def test_absent_finish_reason_is_unchanged(self):
        chat_fn, calls = fake_chat_fn([{"content": "ok"}])
        result = self._turn(chat_fn)
        self.assertEqual(result["reply"], "ok")
        self.assertEqual(calls["count"], 1)

    def test_truncation_with_tool_calls_does_not_retry(self):
        responses = [
            {"content": "", "finish_reason": "length", "tool_calls": [
                {"id": "c1", "type": "function",
                 "function": {"name": "run_command",
                              "arguments": '{"command": "echo hi"}'}},
            ]},
            {"content": "done"},
        ]
        chat_fn, calls = fake_chat_fn(responses)
        result = self._turn(chat_fn)
        # One tool batch then the plain reply — no length-branch retry.
        self.assertEqual(calls["count"], 2)
        self.assertEqual(result["reply"], "done")
        nudges = [m for m in self.store.list_messages(self.chat["id"])
                  if m["content"] == length_retry_text()]
        self.assertEqual(nudges, [])
        # The truncated reply still warns (cap visibility) even though
        # its tool calls are valid and proceed without a retry.
        self.assertEqual(len(self._warn_lines()), 1)

    def test_truncation_with_tool_calls_warns(self):
        responses = [
            {"content": "", "finish_reason": "length", "tool_calls": [
                {"id": "c1", "type": "function",
                 "function": {"name": "run_command",
                              "arguments": '{"command": "echo hi"}'}},
            ]},
            {"content": "done"},
        ]
        chat_fn, _ = fake_chat_fn(responses)
        self._turn(chat_fn, max_tokens=256)
        lines = self._warn_lines()
        self.assertEqual(len(lines), 1)
        self.assertIn("max_tokens=256", lines[0])

    def test_truncated_text_reply_warns_with_cap(self):
        chat_fn, _ = fake_chat_fn(
            [{"content": "partial", "finish_reason": "length"},
             {"content": "done"}])
        self._turn(chat_fn, max_tokens=256)
        lines = self._warn_lines()
        self.assertEqual(len(lines), 1)
        self.assertIn("max_tokens=256", lines[0])
        self.assertIn("completion_tokens", lines[0])


if __name__ == "__main__":
    unittest.main()
