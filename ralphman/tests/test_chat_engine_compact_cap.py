#!/usr/bin/env python3
"""End-to-end tests for the ``compactSummaryMaxChars`` setting as it
flows through a chat turn: the cap is resolved from the turn's settings
dict, enforced by the compact tool, and a missing key falls back to the
tool module's default cap without breaking the turn.
"""

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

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
from chat_engine_helpers import (  # noqa: E402
    SETTINGS,
    ChatEngineTestCase,
    fake_chat_fn,
)


class ChatEngineCompactCapTest(ChatEngineTestCase):

    def _compact_turn(self, summary, settings=None):
        """One turn that seeds a tool result, then compacts it with
        ``summary``; returns the stored compact tool result content."""
        seed_responses = [
            {"content": "", "tool_calls": [{
                "id": "call1", "type": "function",
                "function": {"name": "read_file",
                             "arguments": '{"path": "missing.txt"}'}}]},
            {"content": "seeded"},
        ]
        chat_fn1, _ = fake_chat_fn(seed_responses)
        self._turn(chat_fn1, text="seed turn")
        compact_responses = [
            {"content": "", "tool_calls": [{
                "id": "callc1", "type": "function",
                "function": {"name": "compact",
                             "arguments": json.dumps({"summary": summary})}}]},
            {"content": "done"},
        ]
        chat_fn2, _ = fake_chat_fn(compact_responses)
        kwargs = {} if settings is None else {"settings": settings}
        self._turn(chat_fn2, text="compact turn", **kwargs)
        messages = self.store.list_messages(self.chat["id"])
        return [m for m in messages if m["role"] == "tool"
                and m["tool_call_id"] == "callc1"][0]["content"]

    def test_setting_cap_is_enforced_end_to_end(self):
        # A 100-char cap rejects a 150-char summary even though the
        # module default (8000) would accept it.
        content = self._compact_turn("x" * 150,
                                     settings=dict(SETTINGS,
                                                   compactSummaryMaxChars=100))
        self.assertIn("error", content)
        self.assertIn("the cap is 100", content)
        self.assertEqual(self.store.list_compactions(self.chat["id"]), [])

    def test_setting_cap_above_default_is_honoured_end_to_end(self):
        # A 500-char cap accepts a 150-char summary that the default
        # (8000) would also accept — proving the resolved cap, not the
        # constant, is what the tool checks (with a small cap the
        # rejection in the test above proves the value flows through).
        content = self._compact_turn("x" * 150,
                                     settings=dict(SETTINGS,
                                                   compactSummaryMaxChars=500))
        self.assertNotIn("error", content)
        self.assertEqual(len(self.store.list_compactions(self.chat["id"])), 1)

    def test_missing_setting_key_falls_back_to_default_cap(self):
        # The helper SETTINGS fixture predates the new key: a settings
        # dict without it must fall back to the 8000-char default —
        # a 150-char summary is accepted, nothing breaks.
        self.assertNotIn("compactSummaryMaxChars", SETTINGS)
        content = self._compact_turn("x" * 150)
        self.assertNotIn("error", content)
        self.assertEqual(len(self.store.list_compactions(self.chat["id"])), 1)

    def test_invalid_setting_value_falls_back_to_default_cap(self):
        # A non-int or non-positive value never breaks a turn: the
        # resolver falls back to the default cap and the compact runs.
        # Each bad value gets its own chat so the compactions stay
        # separate (one compaction per chat).
        for bad in ("150", 0, -5, True):
            with self.subTest(bad=bad):
                self.chat = self.store.create_chat("bad-cap")
                content = self._compact_turn("x" * 150,
                                             settings=dict(SETTINGS,
                                                           compactSummaryMaxChars=bad))
                self.assertNotIn("error", content)
                self.assertEqual(
                    len(self.store.list_compactions(self.chat["id"])), 1)


if __name__ == "__main__":
    unittest.main()
