#!/usr/bin/env python3
"""Truncate-mode tests for the chat engine's compaction view.

The ``compactMode`` setting's third variant: ``"truncate"`` drops
EVERYTHING before the latest compact tool call's assistant message
from the API view — user messages, assistant text, tool results, and
image parts all included (the newest-attachment keep exemption does
NOT apply in truncate mode). The compact call's assistant message,
its confirmation result, and every message after them survive
verbatim; the summary rides in the call's own arguments (never
dropped, never placeholdered). The stored transcript stays whole.

This module pins the truncate view at the builder level, the setting
selection/validation semantics, the tool-description selection, and
the mode end-to-end through a turn.

Run with:  python -m unittest ralphman.tests.chat_engine.test_chat_engine_compact_truncate -v
"""

import json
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


import ralphman.chat_engine  # noqa: E402
chat_engine = ralphman.chat_engine  # noqa: F811
from chat_engine_helpers import (  # noqa: E402
    SETTINGS,
    ChatEngineTestCase,
    fake_chat_fn,
)
from db_template import ChatTemplateMixin  # noqa: E402
from test_chat_engine_api_view import _wellformed_errors  # noqa: E402


def _attachment(name="a.png", mime="image/png", data=b"aaaa"):
    import base64
    return {"name": name, "mime": mime,
            "data": base64.b64encode(data).decode("ascii")}


class ResolveCompactModeTest(unittest.TestCase):
    """The setting resolver: only the exact value selects truncate."""

    def test_truncate_selected(self):
        self.assertEqual(
            chat_engine.resolve_compact_mode({"compactMode": "truncate"}),
            "truncate")

    def test_strip_and_placeholder_still_selected(self):
        self.assertEqual(
            chat_engine.resolve_compact_mode({"compactMode": "strip"}),
            "strip")
        self.assertEqual(
            chat_engine.resolve_compact_mode(
                {"compactMode": "placeholder"}), "placeholder")

    def test_missing_malformed_or_unknown_falls_back_to_strip(self):
        for settings in (None, {}, {"compactMode": None},
                         {"compactMode": 5}, {"compactMode": True},
                         {"compactMode": "TRUNCATE"},
                         {"compactMode": "TRuncate"},
                         {"compactMode": ["truncate"]},
                         {"compactMode": {"truncate": True}}):
            with self.subTest(settings=settings):
                self.assertEqual(
                    chat_engine.resolve_compact_mode(settings), "strip")

    def test_surrounding_whitespace_is_trimmed(self):
        self.assertEqual(
            chat_engine.resolve_compact_mode(
                {"compactMode": "  truncate  "}), "truncate")


class TruncateViewTest(unittest.TestCase):
    """The truncate view built by ``build_chat_messages``.

    The fixture is one user turn with an image, one assistant tool
    call with its result, an assistant text reply, then the compact
    call (seq 5) with its confirmation result, then a further user
    turn and assistant reply — so the drop region covers every kind
    of message (including images) and the kept region covers the
    compact call, its result, and later turns.
    """

    HISTORY = [
        {"seq": 1, "role": "user", "content": "early turn",
         "attachments": [_attachment()]},
        {"seq": 2, "role": "assistant", "content": "",
         "tool_calls": [{"id": "call_1", "type": "function",
                         "function": {"name": "run",
                                      "arguments": "{}"}}]},
        {"seq": 3, "role": "tool", "content": "old result",
         "tool_call_id": "call_1"},
        {"seq": 4, "role": "assistant", "content": "early text"},
        {"seq": 5, "role": "assistant", "content": "",
         "tool_calls": [{"id": "callc1", "type": "function",
                         "function": {"name": "compact",
                                      "arguments": json.dumps(
                                          {"summary": "the summary"})}}]},
        {"seq": 6, "role": "tool", "content": "compacted 1 tool result(s)",
         "tool_call_id": "callc1"},
        {"seq": 7, "role": "user", "content": "late turn"},
        {"seq": 8, "role": "assistant", "content": "late text"},
    ]

    #: The recorded compaction covers the OLD tool result (seq 3);
    #: the compact call's own id was never stored at record time.
    COMPACTIONS = [{"id": 1, "tool_call_ids": ["call_1"],
                    "summary": "the summary", "created": 1.0}]

    def _build(self, history=None, compactions=None):
        return chat_engine.build_chat_messages(
            history if history is not None else self.HISTORY,
            compactions=self.COMPACTIONS if compactions is None
            else compactions,
            compact_mode="truncate")

    def test_view_is_exactly_call_result_and_after(self):
        built = self._build()
        # [system, compact-call assistant, compact result, user, text]
        self.assertEqual([m["role"] for m in built],
                         ["system", "assistant", "tool", "user",
                          "assistant"])
        # The compact-call assistant message survives verbatim: its
        # tool_calls entry (the summary in the arguments) is intact.
        call = built[1]
        self.assertEqual(call["tool_calls"][0]["id"], "callc1")
        self.assertEqual(
            json.loads(call["tool_calls"][0]["function"]["arguments"]),
            {"summary": "the summary"})
        # Its result survives verbatim.
        self.assertEqual(built[2]["tool_call_id"], "callc1")
        self.assertEqual(built[2]["content"], "compacted 1 tool result(s)")
        # Everything after the call survives.
        self.assertEqual(built[3]["content"], "late turn")
        self.assertEqual(built[4]["content"], "late text")

    def test_messages_before_the_call_are_dropped(self):
        built = self._build()
        contents = [m.get("content") for m in built
                    if isinstance(m.get("content"), str)]
        # User turns and assistant text before the call are gone.
        self.assertNotIn("early turn", contents)
        self.assertNotIn("early text", contents)
        # The old tool result is gone with its announcing assistant.
        tool_ids = [m.get("tool_call_id") for m in built
                    if m["role"] == "tool"]
        self.assertEqual(tool_ids, ["callc1"])

    def test_images_before_the_call_drop_with_their_message(self):
        built = self._build()
        # The newest-attachment keep exemption does NOT apply in
        # truncate mode: the pre-cutoff user message (with its image)
        # is dropped entirely. The kept user turn has no attachments.
        self.assertEqual(built[3]["content"], "late turn")
        for message in built[1:]:
            self.assertNotIsInstance(message.get("content"), list)

    def test_summary_never_rides_a_dropped_or_placeholdered_row(self):
        built = self._build()
        for message in built:
            content = message.get("content")
            if isinstance(content, str):
                self.assertNotIn("the summary", content)
            self.assertNotEqual(content, chat_engine.PLACEHOLDER_CONTENT)
        # The summary survives exactly once, in the call's arguments.
        call = [m for m in built if m["role"] == "assistant"
                and m.get("tool_calls")][0]
        args = call["tool_calls"][0]["function"]["arguments"]
        self.assertIn("the summary", args)

    def test_pairing_contract_holds(self):
        # Every kept tool call keeps its result: the kept region
        # starts AT the compact call's assistant message, so the
        # orphan-tool/orphan-call contract the API view pins holds.
        self.assertEqual(_wellformed_errors(self._build()[1:]), [])

    def test_chained_compact_drops_earlier_summary_region(self):
        # A second truncate compact at seq 9: the cutoff moves to it,
        # so the FIRST compact call (seq 5) and its summary result are
        # themselves dropped — the new summary supersedes the old.
        history = self.HISTORY + [
            {"seq": 9, "role": "assistant", "content": "",
             "tool_calls": [{"id": "callc2", "type": "function",
                             "function": {"name": "compact",
                                          "arguments": json.dumps(
                                              {"summary": "summary two"})}}]},
            {"seq": 10, "role": "tool",
             "content": "compacted 2 tool result(s)",
             "tool_call_id": "callc2"},
        ]
        compactions = self.COMPACTIONS + [
            {"id": 2, "tool_call_ids": ["call_1", "callc1"],
             "summary": "summary two", "created": 2.0},
        ]
        built = self._build(history, compactions)
        self.assertEqual([m["role"] for m in built],
                         ["system", "assistant", "tool"])
        call = built[1]
        self.assertEqual(call["tool_calls"][0]["id"], "callc2")
        self.assertIn("summary two",
                      call["tool_calls"][0]["function"]["arguments"])
        # The earlier summary region is gone from the view.
        self.assertNotIn("the summary",
                         json.dumps(call["tool_calls"][0]["function"]))
        self.assertNotIn("the summary", built[2]["content"])

    def test_no_compactions_matches_the_plain_view(self):
        # No compactions: no cutoff fires — the plain unstripped view
        # (the system note still describes the mode in force).
        built = self._build(compactions=[])
        plain = chat_engine.build_chat_messages(self.HISTORY,
                                                compact_mode="strip")
        self.assertEqual([m["role"] for m in built],
                         [m["role"] for m in plain])
        self.assertEqual(len(built), len(plain))
        for kept, baseline in zip(built[1:], plain[1:], strict=True):
            self.assertEqual(kept["role"], baseline["role"])
            self.assertEqual(kept["content"], baseline["content"])

    def test_unidentifiable_compact_call_keeps_the_plain_view(self):
        # A compaction record with no compact-name call in the history
        # (e.g. a record from a transcript whose compact call was lost):
        # nothing is dropped on a guess — the plain rows survive
        # verbatim (truncate mode has no placeholder rows).
        history = [
            {"seq": 1, "role": "user", "content": "early turn"},
            {"seq": 2, "role": "assistant", "content": "",
             "tool_calls": [{"id": "call_1", "type": "function",
                             "function": {"name": "run",
                                          "arguments": "{}"}}]},
            {"seq": 3, "role": "tool", "content": "old result",
             "tool_call_id": "call_1"},
        ]
        built = self._build(history)
        self.assertEqual([m["role"] for m in built],
                         ["system", "user", "assistant", "tool"])
        self.assertEqual(built[3]["content"], "old result")

    def test_stored_rows_are_never_touched(self):
        history = [dict(m) for m in self.HISTORY]
        self._build(history)
        self.assertEqual(history[2]["content"], "old result")
        self.assertEqual(len(history), len(self.HISTORY))

    def test_system_note_describes_the_truncate_rules(self):
        built = self._build()
        self.assertIn(chat_engine.COMPACT_TOOL_NOTE_TRUNCATE,
                      built[0]["content"])


class TruncateStoredRebuildTest(ChatTemplateMixin, unittest.TestCase):
    """Resume-style rebuild: stored rows + compaction records only.

    The store comes from the shared chat template harness (setUp copies
    the pre-migrated catalogue into the per-test directory).
    """

    def _seed(self):
        """Rebuild the fixture's history/compactions through the store
        round-trip (``add_message``/``record_compaction`` ->
        ``list_messages``/``list_compactions``)."""
        chat = self.store.create_chat("Truncate")
        stored = [
            self.store.add_message(chat["id"], "user", "early turn",
                                   attachments=[_attachment()]),
            self.store.add_message(chat["id"], "assistant", "",
                                   tool_calls=[{"id": "call_1",
                                                "type": "function",
                                                "function": {"name": "run",
                                                             "arguments": "{}"}}]),
            self.store.add_message(chat["id"], "tool", "old result",
                                   tool_call_id="call_1"),
            self.store.add_message(chat["id"], "assistant", "early text"),
            self.store.add_message(chat["id"], "assistant", "",
                                   tool_calls=[{"id": "callc1",
                                                "type": "function",
                                                "function": {"name": "compact",
                                                             "arguments": json.dumps(
                                                                 {"summary":
                                                                  "the summary"})}}]),
            self.store.add_message(chat["id"], "tool",
                                   "compacted 1 tool result(s)",
                                   tool_call_id="callc1"),
            self.store.add_message(chat["id"], "user", "late turn"),
        ]
        record = self.store.record_compaction(chat["id"], ["call_1"],
                                              "the summary")
        return chat, stored, record

    def test_rebuild_from_stored_rows_is_deterministic(self):
        chat, stored, record = self._seed()
        history = self.store.list_messages(chat["id"])
        compactions = self.store.list_compactions(chat["id"])
        # The round-trip preserves the marker shape the cutoff reads.
        self.assertEqual([m["seq"] for m in history], list(range(1, 8)))
        build1 = chat_engine.build_chat_messages(
            history, compactions=compactions, compact_mode="truncate")
        build2 = chat_engine.build_chat_messages(
            history, compactions=compactions, compact_mode="truncate")
        self.assertEqual(build1, build2)
        self.assertEqual([m["role"] for m in build1],
                         ["system", "assistant", "tool", "user"])
        self.assertEqual(build1[1]["tool_calls"][0]["id"], "callc1")
        self.assertEqual(build1[2]["content"], "compacted 1 tool result(s)")
        # The stored rows stay whole after the round-trip rebuild.
        self.assertEqual(len(self.store.list_messages(chat["id"])), 7)
        self.assertEqual(len(compactions), 1)
        self.assertEqual(compactions[0]["tool_call_ids"], ["call_1"])


class TruncateTurnTest(ChatEngineTestCase):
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

    def test_truncate_mode_end_to_end(self):
        settings = dict(SETTINGS, compactMode="truncate")
        all_messages = self._compact_turn("the file was missing",
                                          settings=settings)
        second_call = all_messages[1]
        # The system note describes the truncate rules.
        system = second_call[0]["content"]
        self.assertIn(chat_engine.COMPACT_TOOL_NOTE_TRUNCATE, system)
        self.assertNotIn(chat_engine.COMPACT_TOOL_NOTE, system)
        # Everything before the compact call is dropped: the seed
        # turn's user message, its assistant tool call, and its tool
        # result are all gone.
        tool_ids = [m.get("tool_call_id") for m in second_call
                    if m["role"] == "tool"]
        self.assertEqual(tool_ids, ["callc1"])
        self.assertNotIn("seed turn",
                         [m.get("content") for m in second_call])
        # The compact call survives with its summary arguments, and
        # its result carries the confirmation.
        call = [m for m in second_call if m["role"] == "assistant"
                and m.get("tool_calls")][0]
        self.assertIn("the file was missing",
                      call["tool_calls"][0]["function"]["arguments"])
        compact_content = next(
            m for m in second_call if m["role"] == "tool"
            and m["tool_call_id"] == "callc1")["content"]
        self.assertIn("tool result(s)", compact_content)
        # The mode-accurate line: truncate reports the real drop (the
        # messages before the call, of which the seed turn's one tool
        # result is the only tool result), not the recorded count.
        self.assertIn("everything before this tool call was dropped",
                      compact_content)
        self.assertIn("1 tool result(s)", compact_content)
        # Well-formedness: no orphan tool_calls entry, no orphan tool
        # message in the next model call.
        self.assertEqual(_wellformed_errors(second_call), [])

    def test_unset_setting_keeps_strip_behavior(self):
        all_messages = self._compact_turn("the file was missing")
        second_call = all_messages[1]
        # The strip-mode note and the omission behavior are the
        # baseline: the seed turn survives except the compacted result.
        self.assertIn(chat_engine.COMPACT_TOOL_NOTE,
                      second_call[0]["content"])
        self.assertNotIn(chat_engine.COMPACT_TOOL_NOTE_TRUNCATE,
                         second_call[0]["content"])
        tool_ids = [m.get("tool_call_id") for m in second_call
                    if m["role"] == "tool"]
        self.assertEqual(tool_ids, ["callc1"])
        self.assertIn("seed turn",
                      [m.get("content") for m in second_call])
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


class TruncateSpecSelectionTest(unittest.TestCase):
    """The compact tool's registered description follows the mode."""

    def test_truncate_description_matches_the_mode_map(self):
        from tools.chat_support.compact import (TOOL_SPEC, TOOL_SPEC_DESCRIPTIONS,
                                   compact_spec_for)
        spec = compact_spec_for("truncate")
        self.assertEqual(spec["function"]["name"], "compact")
        self.assertEqual(spec["function"]["description"],
                         TOOL_SPEC_DESCRIPTIONS["truncate"])
        self.assertNotEqual(spec["function"]["description"],
                            TOOL_SPEC["function"]["description"])
        self.assertEqual(compact_spec_for("truncate"), spec)

    def test_registry_spec_is_never_mutated(self):
        from tools.chat_support.chat_registry import COMPACT_SPEC
        from tools.chat_support.compact import compact_spec_for
        strip_desc = COMPACT_SPEC["function"]["description"]
        truncate_params = compact_spec_for("truncate")[
            "function"]["parameters"]
        registry_params = COMPACT_SPEC["function"]["parameters"]
        compact_spec_for("truncate", max_chars=12000)
        self.assertEqual(COMPACT_SPEC["function"]["description"],
                         strip_desc)
        self.assertEqual(COMPACT_SPEC["function"]["parameters"],
                         registry_params)
        # The built copy carries its own parameters block, so the
        # registry's parameters dict is untouched even after a build.
        self.assertIsNot(truncate_params, registry_params)


class CompactModeValidationTest(unittest.TestCase):
    """Settings validation accepts the new choice."""

    def test_choices_include_truncate(self):
        from ralphman.settings.validation import COMPACT_MODE_CHOICES
        self.assertEqual(COMPACT_MODE_CHOICES,
                         ("strip", "placeholder", "truncate"))

    def test_validate_settings_roundtrip(self):
        from ralphman.settings.validation import validate_settings
        result = validate_settings({"compactMode": "truncate"})
        self.assertEqual(result["compactMode"], "truncate")

    def test_validate_settings_rejects_unknown_mode(self):
        from ralphman.settings.validation import validate_settings
        with self.assertRaises(ValueError):
            validate_settings({"compactMode": "delete"})


if __name__ == "__main__":
    unittest.main()
