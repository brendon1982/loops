#!/usr/bin/env python3
"""Placeholder-mode tests for the chat engine's compaction view.

The ``compactMode`` setting selects between the two compact variants:
the default ``"strip"`` (pinned elsewhere — the compacted rows are
omitted; see ``test_chat_engine_builder.py``) and the new
``"placeholder"``, where every message keeps its place: a compacted
tool result's content is swapped for a pointer placeholder (never the
summary text — the summary survives once in the compact tool call's
own arguments; the result is a confirmation line), and the assistant
message keeps its
``tool_calls`` entry intact, so pairing is preserved by construction.

This module pins the placeholder view at the builder level, the
setting-selection semantics, and the mode end-to-end through a turn.

Run with:  python -m unittest ralphman.tests.chat_engine.test_chat_engine_compact_placeholder -v
"""

import json
import os
import sys
import copy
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


import ralphman.chat_engine  # noqa: E402
chat_engine = ralphman.chat_engine  # noqa: F811
from chat_engine_helpers import (  # noqa: E402
    SETTINGS,
    ChatEngineTestCase,
    fake_chat_fn,
)
from test_chat_engine_api_view import _wellformed_errors  # noqa: E402

PLACEHOLDER = chat_engine.PLACEHOLDER_CONTENT


def _attachment(name="a.png", mime="image/png", data=b"aaaa"):
    import base64
    return {"name": name, "mime": mime,
            "data": base64.b64encode(data).decode("ascii")}


class ResolveCompactModeTest(unittest.TestCase):
    """The setting resolver: only the exact value selects the new mode."""

    def test_placeholder_selected(self):
        self.assertEqual(
            chat_engine.resolve_compact_mode({"compactMode": "placeholder"}),
            "placeholder")

    def test_strip_selected(self):
        self.assertEqual(
            chat_engine.resolve_compact_mode({"compactMode": "strip"}),
            "strip")

    def test_missing_malformed_or_unknown_falls_back_to_strip(self):
        for settings in (None, {}, {"compactMode": None},
                         {"compactMode": 5}, {"compactMode": True},
                         {"compactMode": "STRIP"},
                         {"compactMode": ["placeholder"]}):
            with self.subTest(settings=settings):
                self.assertEqual(
                    chat_engine.resolve_compact_mode(settings), "strip")


class PlaceholderViewTest(unittest.TestCase):
    """The placeholder view built by ``build_chat_messages``."""

    HISTORY = [
        {"role": "user", "content": "do the thing"},
        {"role": "assistant", "content": "",
         "tool_calls": [{"id": "call_1", "type": "function",
                         "function": {"name": "run", "arguments": "{}"}}]},
        {"role": "tool", "content": "result one", "tool_call_id": "call_1"},
        {"role": "assistant", "content": "done"},
    ]

    SUMMARY = "ran the thing"
    COMPACTIONS = [{"id": 1, "tool_call_ids": ["call_1"],
                    "summary": SUMMARY, "created": 1.0}]

    def _build(self, history=None, compactions=None):
        return chat_engine.build_chat_messages(
            history if history is not None else self.HISTORY,
            compactions=self.COMPACTIONS if compactions is None
            else compactions,
            compact_mode="placeholder")

    def test_stripped_tool_row_kept_with_pointer_content(self):
        built = self._build()
        tools = [m for m in built if m["role"] == "tool"]
        # The compacted row is NOT omitted: it stays in place with its
        # id, carrying only the pointer placeholder.
        self.assertEqual(len(tools), 1)
        self.assertEqual(tools[0]["tool_call_id"], "call_1")
        self.assertEqual(tools[0]["content"], PLACEHOLDER)

    def test_assistant_tool_calls_kept_intact(self):
        built = self._build()
        announcing = [m for m in built
                      if m["role"] == "assistant" and m.get("tool_calls")]
        # The assistant message that issued the call keeps both its
        # content and its tool_calls entry (strip mode would drop them).
        self.assertEqual(len(announcing), 1)
        self.assertEqual(announcing[0]["content"], "")
        self.assertEqual(
            [c["id"] for c in announcing[0]["tool_calls"]], ["call_1"])

    def test_no_row_embeds_the_summary(self):
        built = self._build()
        for message in built:
            content = message.get("content")
            if isinstance(content, str):
                self.assertNotIn(self.SUMMARY, content)

    def test_message_count_and_order_match_the_baseline(self):
        baseline = chat_engine.build_chat_messages(
            self.HISTORY, compactions=self.COMPACTIONS,
            strip_compacted=False)
        built = self._build()
        self.assertEqual(len(built), len(baseline))
        self.assertEqual([m["role"] for m in built],
                         [m["role"] for m in baseline])

    def test_no_compactions_matches_the_plain_view(self):
        # No compactions: no placeholder anywhere — the message rows
        # are the plain unstripped view. (The system note differs from
        # the strip-mode build by design: it describes the mode in
        # force, which is still placeholder here.)
        built = self._build(compactions=[])
        plain = chat_engine.build_chat_messages(self.HISTORY)
        self.assertEqual(built[1:], plain[1:])
        for message in built[1:]:
            self.assertNotEqual(message.get("content"), PLACEHOLDER)

    def test_strip_setting_is_the_default_selection(self):
        # With no compact_mode parameter and no setting, the builder
        # resolves strip mode: the strip-mode omission applies.
        built = chat_engine.build_chat_messages(
            self.HISTORY, compactions=self.COMPACTIONS)
        self.assertNotIn("tool", [m["role"] for m in built])

    def test_image_strip_rule_still_applies(self):
        history = [
            {"seq": 1, "role": "user", "content": "first look",
             "attachments": [_attachment()]},
            {"seq": 2, "role": "assistant", "content": "",
             "tool_calls": [{"id": "call_1", "type": "function",
                             "function": {"name": "run",
                                          "arguments": "{}"}}]},
            {"seq": 3, "role": "tool", "content": "result",
             "tool_call_id": "call_1"},
            {"seq": 4, "role": "assistant", "content": "done"},
            {"seq": 5, "role": "user", "content": "newest look",
             "attachments": [_attachment()]},
        ]
        built = self._build(history)
        users = [m for m in built if m["role"] == "user"]
        self.assertEqual(len(users), 2)
        # The older message lost its image parts (text only)...
        self.assertEqual(users[0]["content"], "first look")
        # ...while the newest keeps them.
        self.assertEqual(
            [p["type"] for p in users[1]["content"]], ["text", "image_url"])

    def test_stored_rows_are_never_touched(self):
        history = [dict(m) for m in self.HISTORY]
        self._build(history)
        self.assertEqual(history[2]["content"], "result one")


class PlaceholderCompactToolResultTest(unittest.TestCase):
    """The compact tool's own result is never placeholdered.

    Record-before-exists construction guarantees the compact call's id
    is not in the compacted set: the compaction is recorded while the
    compact result message does not exist yet, and the eligible-id
    collection only sees stored tool messages.
    """

    def test_compact_result_not_in_compacted_set_and_keeps_content(self):
        history = [
            {"role": "user", "content": "compact this"},
            {"role": "assistant", "content": "",
             "tool_calls": [{"id": "call_old", "type": "function",
                             "function": {"name": "run",
                                          "arguments": "{}"}}]},
            {"role": "tool", "content": "old result",
             "tool_call_id": "call_old"},
            {"role": "assistant", "content": "",
             "tool_calls": [{"id": "callc1", "type": "function",
                             "function": {"name": "compact",
                                          "arguments": "{}"}}]},
            {"role": "tool", "content": "compacted 1 tool result(s)",
             "tool_call_id": "callc1"},
            {"role": "assistant", "content": "done"},
        ]
        # The recorded compaction covers only the OLD result: the
        # compact call's own id was never stored when it was recorded.
        compactions = [{"id": 1, "tool_call_ids": ["call_old"],
                        "summary": "the summary", "created": 1.0}]
        built = chat_engine.build_chat_messages(
            history, compactions=compactions, compact_mode="placeholder")
        results = [m for m in built if m["role"] == "tool"]
        by_id = {m["tool_call_id"]: m for m in results}
        self.assertEqual(by_id["call_old"]["content"], PLACEHOLDER)
        # The compact tool's own result keeps its confirmation text.
        self.assertEqual(by_id["callc1"]["content"],
                         "compacted 1 tool result(s)")


class PlaceholderTurnTest(ChatEngineTestCase):
    """The mode flows end-to-end through a turn and a mid-turn rebuild."""

    def _compact_turn(self, summary, settings=None):
        """Seed one tool result, then compact it; return the fake's
        recorded message lists per model call."""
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
        chat_fn2, calls = fake_chat_fn(compact_responses)
        kwargs = {} if settings is None else {"settings": settings}
        self._turn(chat_fn2, text="compact turn", **kwargs)
        return calls["all_messages"]

    def test_placeholder_mode_end_to_end(self):
        settings = dict(SETTINGS, compactMode="placeholder")
        all_messages = self._compact_turn("the file was missing",
                                          settings=settings)
        second_call = all_messages[1]
        # The system note describes the placeholder rules, not strip.
        system = second_call[0]["content"]
        self.assertIn(chat_engine.COMPACT_TOOL_NOTE_PLACEHOLDER, system)
        self.assertNotIn(chat_engine.COMPACT_TOOL_NOTE, system)
        # The compacted seed result is placeholdered in place.
        results = {m["tool_call_id"]: m for m in second_call
                   if m["role"] == "tool"}
        self.assertEqual(results["call1"]["content"], PLACEHOLDER)
        self.assertNotIn("the file was missing", results["call1"]["content"])
        # The compact tool's own result carries its confirmation.
        self.assertIn("tool result(s)", results["callc1"]["content"])
        # No row embeds the summary text.
        for message in second_call:
            content = message.get("content")
            if isinstance(content, str):
                self.assertNotIn("the file was missing", content)
        # Well-formedness: no orphan tool_calls entry, no orphan tool
        # message in the next model call.
        self.assertEqual(_wellformed_errors(second_call), [])

    def test_unset_setting_keeps_strip_behavior(self):
        all_messages = self._compact_turn("the file was missing")
        second_call = all_messages[1]
        # The strip-mode note and the omission behavior are the
        # baseline: the compacted seed result is gone entirely.
        self.assertIn(chat_engine.COMPACT_TOOL_NOTE,
                      second_call[0]["content"])
        self.assertNotIn(chat_engine.COMPACT_TOOL_NOTE_PLACEHOLDER,
                         second_call[0]["content"])
        tool_ids = [m.get("tool_call_id") for m in second_call
                    if m["role"] == "tool"]
        self.assertEqual(tool_ids, ["callc1"])
        self.assertEqual(_wellformed_errors(second_call), [])

    def test_malformed_setting_falls_back_to_strip(self):
        settings = dict(SETTINGS, compactMode={"nope": True})
        all_messages = self._compact_turn("the file was missing",
                                          settings=settings)
        second_call = all_messages[1]
        self.assertIn(chat_engine.COMPACT_TOOL_NOTE,
                      second_call[0]["content"])
        tool_ids = [m.get("tool_call_id") for m in second_call
                    if m["role"] == "tool"]
        self.assertEqual(tool_ids, ["callc1"])


class CompactSpecSelectionTest(unittest.TestCase):
    """The compact tool's registered description follows the mode.

    One spec entry ships per settings selection under the shared tool
    name ``compact``; its description must describe exactly the mode's
    rules, and the registry's spec dict is never mutated.
    """

    def test_each_mode_gets_its_own_description_under_one_name(self):
        from tools.chat_support.compact import (TOOL_SPEC, TOOL_SPEC_DESCRIPTIONS,
                                   compact_spec_for)
        for mode in ("strip", "placeholder"):
            spec = compact_spec_for(mode)
            self.assertEqual(spec["function"]["name"], "compact")
            self.assertEqual(spec["function"]["description"],
                             TOOL_SPEC_DESCRIPTIONS[mode])
        self.assertEqual(compact_spec_for("strip")["function"]["description"],
                         TOOL_SPEC["function"]["description"])
        self.assertNotEqual(
            compact_spec_for("strip")["function"]["description"],
            compact_spec_for("placeholder")["function"]["description"])

    def test_registry_spec_is_never_mutated(self):
        from tools.chat_support.chat_registry import COMPACT_SPEC
        from tools.chat_support.compact import (MAX_SUMMARY_CHARS,
                                   TOOL_SPEC_DESCRIPTIONS,
                                   compact_spec_for)
        strip_desc = COMPACT_SPEC["function"]["description"]
        strip_params = copy.deepcopy(COMPACT_SPEC["function"]["parameters"])
        built = compact_spec_for("placeholder", max_chars=12000)
        self.assertEqual(COMPACT_SPEC["function"]["description"],
                         strip_desc)
        self.assertEqual(strip_desc,
                         TOOL_SPEC_DESCRIPTIONS["strip"])
        # The built copy's parameters block (with the interpolated
        # cap) is its own dict; the registry's parameters stay as they
        # were before the build.
        self.assertIn("at most 12000 characters",
                      built["function"]["parameters"]["properties"]["summary"]
                      ["description"])
        self.assertEqual(COMPACT_SPEC["function"]["parameters"], strip_params)


if __name__ == "__main__":
    unittest.main()
