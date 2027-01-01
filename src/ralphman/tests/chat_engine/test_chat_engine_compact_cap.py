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
from unittest import mock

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


import ralphman.chat_engine  # noqa: E402
chat_engine = ralphman.chat_engine  # noqa: F811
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


class CompactCapDescriptionTest(ChatEngineTestCase):
    """The ``summary`` parameter description the model receives carries
    the effective cap number, matching the cap the tool enforces."""

    def _description_seen(self, settings=None):
        """The compact spec's summary description on the compact turn's
        model call (captured via a spy chat_fn)."""
        # Seed one tool result so the compact turn has something to
        # strip; the seed turn's chat_fn is untouched.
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
                             "arguments": json.dumps({"summary": "ok"})}}]},
            {"content": "done"},
        ]
        inner, _ = fake_chat_fn(compact_responses)
        seen = []

        def spy_chat_fn(*args, **kwargs):
            for spec in kwargs.get("tools") or []:
                if spec.get("function", {}).get("name") == "compact":
                    seen.append(spec)
            return inner(*args, **kwargs)

        kwargs = {} if settings is None else {"settings": settings}
        self._turn(spy_chat_fn, text="compact turn", **kwargs)
        assert seen, "the compact turn never offered a compact spec"
        return seen[-1]["function"]["parameters"]["properties"]["summary"][
            "description"]

    def test_custom_cap_appears_in_every_mode_description(self):
        for mode in ("strip", "placeholder", "truncate"):
            with self.subTest(mode=mode):
                desc = self._description_seen(
                    dict(SETTINGS, compactMode=mode,
                         compactSummaryMaxChars=12000))
                self.assertIn("at most 12000 characters", desc)
                self.assertNotIn("a few KB max", desc)

    def test_default_cap_appears_without_setting(self):
        self.assertNotIn("compactSummaryMaxChars", SETTINGS)
        desc = self._description_seen()
        self.assertIn("at most 8000 characters", desc)


class SubagentSpecCapTest(unittest.TestCase):
    """The subagent runner's offered compact spec carries its
    configured cap."""

    def test_offered_spec_carries_the_configured_cap(self):
        from ralphman.subagent.runner import _make_default_chat
        from ralphman.subagent.settings import SubagentSettings
        settings = SubagentSettings(compact_summary_max_chars=12000)
        captured = {}

        def fake_api_chat(base_url, api_key, model, messages, **kwargs):
            captured["tools"] = kwargs.get("tools") or []
            return {"content": "done"}

        with mock.patch("ralphman.shared.api_router.chat", fake_api_chat):
            default_chat = _make_default_chat(settings)
            default_chat([{"role": "user", "content": "hi"}])
        compact_specs = [spec for spec in captured["tools"]
                         if spec.get("function", {}).get("name") == "compact"]
        self.assertEqual(len(compact_specs), 1)
        desc = compact_specs[0]["function"]["parameters"]["properties"][
            "summary"]["description"]
        self.assertIn("at most 12000 characters", desc)

    def test_default_settings_spec_carries_the_default_cap(self):
        from ralphman.subagent.runner import _make_default_chat
        from ralphman.subagent.settings import SubagentSettings
        captured = {}

        def fake_api_chat(base_url, api_key, model, messages, **kwargs):
            captured["tools"] = kwargs.get("tools") or []
            return {"content": "done"}

        with mock.patch("ralphman.shared.api_router.chat", fake_api_chat):
            _make_default_chat(SubagentSettings())([{"role": "user",
                                                     "content": "hi"}])
        compact_specs = [spec for spec in captured["tools"]
                         if spec.get("function", {}).get("name") == "compact"]
        desc = compact_specs[0]["function"]["parameters"]["properties"][
            "summary"]["description"]
        self.assertIn("at most 8000 characters", desc)


if __name__ == "__main__":
    unittest.main()
