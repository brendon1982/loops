#!/usr/bin/env python3
"""Truncate-mode compaction tests for :mod:`ralphman.subagent.runner`.

The ``compactMode=truncate`` counterpart of
``test_subagent_runner_compaction`` (strip) and
``test_subagent_runner_compaction_placeholder`` (placeholder):
truncate mode changes only the API view and the offered spec's
description text — the record, the eligibility rules, and the other
modes themselves are unchanged.

The view rule (the chat engine's truncate semantics, shared via
``truncate_cutoff_seq``): everything before the latest compact tool
call's assistant message drops from the API view — user turns,
assistant text, tool results, images included — while the call, its
summary result, and everything after them survive verbatim. The
cutoff is derivable from the persisted transcript + compaction rows
alone, so a restart-resumed run rebuilds a byte-identical view.

Covers (fake chat_fn only — no network, no real data dir):

* the view-builder invariants: the drop region, the kept region,
  chained truncates, the no-cutoff fallbacks, and the
  restart-resume determinism;
* the end-to-end run behavior: the truncate note on the system
  message, the dropped view the model sees on the next call, and the
  default settings still resolving strip.

Run with:  python -m unittest
    ralphman.tests.subagent.test_subagent_runner_compaction_truncate -v
"""

import json
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_HERE, ".."))
sys.path.insert(0, os.path.join(_HERE, "..", "migrations"))
sys.path.insert(0, _HERE)

try:
    from ralphman import migrations  # noqa: F401
except ImportError:  # running with ralphman/ itself on sys.path (server)
    import migrations  # noqa: F401

import chat_migrations  # noqa: F401,E402  (registers the schemas)

from shared import network_guard  # noqa: E402
from ralphman.chat_engine.context import (  # noqa: E402
    COMPACT_TOOL_NOTE,
    COMPACT_TOOL_NOTE_PLACEHOLDER,
    COMPACT_TOOL_NOTE_TRUNCATE,
)


def setUpModule():
    """Install the fail-fast network guard (AGENTS.md requirement)."""
    network_guard.setUpModule()


def tearDownModule():
    """Restore the real ``socket.create_connection``."""
    network_guard.tearDownModule()

from ralphman.subagent.compaction import (  # noqa: E402
    build_run_api_view,
)
from ralphman.subagent.runner import (  # noqa: E402
    STATUS_COMPLETE,
)
from ralphman.subagent.settings import SubagentSettings  # noqa: E402

_CHAT_ENGINE_TESTS = os.path.join(_HERE, "chat_engine")
if _CHAT_ENGINE_TESTS not in sys.path:
    sys.path.insert(0, _CHAT_ENGINE_TESTS)
from test_chat_engine_api_view import (  # noqa: E402
    _wellformed_errors,
)

_LOOP_TESTS = os.path.join(_HERE, "..", "loop", "tests")
if _LOOP_TESTS not in sys.path:
    sys.path.insert(0, _LOOP_TESTS)
from fakes import FakeChat, tool_call  # noqa: E402

from subagent_runner_helpers import (  # noqa: E402
    REPORT_ARGS,
    SubagentRunnerTemplateMixin,
)


def _seq_transcript():
    """A transcript mirroring the chat truncate fixture: one early
    user turn with an image attachment, one assistant tool call with
    its result, an assistant text reply, then the compact call with
    its confirmation, then a further user turn and assistant reply.

    ``seq`` values come from the store's ordering (each stored row
    carries one), so the builder-level fixture exercises the same
    cutoff derivation a resumed run reads.
    """
    return [
        {"seq": 1, "role": "user", "content": "early turn"},
        {"seq": 2, "role": "assistant", "content": "",
         "tool_calls": [{"id": "c1", "type": "function",
                         "function": {"name": "read_file",
                                      "arguments": "{}"}}]},
        {"seq": 3, "role": "tool", "tool_call_id": "c1",
         "content": "old result"},
        {"seq": 4, "role": "assistant", "content": "early text"},
        {"seq": 5, "role": "assistant", "content": "",
         "tool_calls": [{"id": "c2", "type": "function",
                         "function": {"name": "compact",
                                      "arguments": json.dumps(
                                          {"summary": "the summary"})}}]},
        {"seq": 6, "role": "tool", "tool_call_id": "c2",
         "content": "compacted 1 tool result(s)"},
        {"seq": 7, "role": "user", "content": "late turn"},
        {"seq": 8, "role": "assistant", "content": "late text"},
    ]


#: The recorded compaction covers the OLD tool result (c1); the
#: compact call's own id was never stored at record time (the
#: record-before-exists construction).
COMPACTIONS = [{"id": 1, "tool_call_ids": ["c1"],
                "summary": "the summary", "created": 1.0}]


class SubagentTruncateViewTest(unittest.TestCase):
    """The ``compact_mode="truncate"`` view builder invariants."""

    def test_view_is_exactly_call_result_and_after(self):
        view = build_run_api_view(_seq_transcript(), COMPACTIONS, "sys",
                                  compact_mode="truncate")
        # [system, compact-call assistant, compact result, user, text]
        self.assertEqual([m["role"] for m in view],
                         ["system", "assistant", "tool", "user",
                          "assistant"])
        # The compact-call assistant message survives verbatim: its
        # tool_calls entry (the summary in the arguments) is intact.
        call = view[1]
        self.assertEqual(call["tool_calls"][0]["id"], "c2")
        self.assertEqual(
            json.loads(call["tool_calls"][0]["function"]["arguments"]),
            {"summary": "the summary"})
        # Its result survives verbatim, and everything after the call.
        self.assertEqual(view[2]["tool_call_id"], "c2")
        self.assertEqual(view[2]["content"], "compacted 1 tool result(s)")
        self.assertEqual(view[3]["content"], "late turn")
        self.assertEqual(view[4]["content"], "late text")

    def test_messages_before_the_call_are_dropped(self):
        view = build_run_api_view(_seq_transcript(), COMPACTIONS, "sys",
                                  compact_mode="truncate")
        contents = [m.get("content") for m in view
                    if isinstance(m.get("content"), str)]
        # User turns and assistant text before the call are gone.
        self.assertNotIn("early turn", contents)
        self.assertNotIn("early text", contents)
        # The old tool result is gone with its announcing assistant.
        tool_ids = [m.get("tool_call_id") for m in view
                    if m["role"] == "tool"]
        self.assertEqual(tool_ids, ["c2"])

    def test_images_before_the_call_drop_with_their_message(self):
        # The newest-attachment exemption does NOT apply in truncate
        # mode: a pre-cutoff message carrying an image attachment is
        # dropped entirely, while the kept region survives verbatim.
        transcript = _seq_transcript()
        transcript[0]["attachments"] = [
            {"name": "a.png", "mime": "image/png", "data": "aGVsbG8="}]
        view = build_run_api_view(transcript, COMPACTIONS, "sys",
                                  compact_mode="truncate")
        # The early user message (image included) is gone.
        self.assertNotIn("early turn",
                         [m.get("content") for m in view])
        self.assertEqual([m["role"] for m in view],
                         ["system", "assistant", "tool", "user",
                          "assistant"])

    def test_summary_never_rides_a_dropped_row(self):
        view = build_run_api_view(_seq_transcript(), COMPACTIONS, "sys",
                                  compact_mode="truncate")
        for message in view:
            content = message.get("content")
            if isinstance(content, str):
                self.assertNotIn("the summary", content)
        # The summary survives exactly once, in the call's arguments.
        args = view[1]["tool_calls"][0]["function"]["arguments"]
        self.assertIn("the summary", args)

    def test_pairing_contract_holds(self):
        # Every kept tool call keeps its result: the kept region
        # starts AT the compact call's assistant message.
        view = build_run_api_view(_seq_transcript(), COMPACTIONS, "sys",
                                  compact_mode="truncate")
        self.assertEqual(_wellformed_errors(view[1:]), [])

    def test_chained_compact_drops_earlier_summary_region(self):
        # A second truncate compact (c4): the cutoff moves to it, so
        # the FIRST compact call (c2) and its summary result are
        # themselves dropped — the new summary supersedes the old.
        transcript = _seq_transcript() + [
            {"seq": 9, "role": "assistant", "content": "",
             "tool_calls": [{"id": "c4", "type": "function",
                             "function": {"name": "compact",
                                          "arguments": json.dumps(
                                              {"summary":
                                               "summary two"})}}]},
            {"seq": 10, "role": "tool", "tool_call_id": "c4",
             "content": "compacted 2 tool result(s)"},
        ]
        compactions = COMPACTIONS + [
            {"id": 2, "tool_call_ids": ["c1", "c2"],
             "summary": "summary two", "created": 2.0},
        ]
        view = build_run_api_view(transcript, compactions, "sys",
                                  compact_mode="truncate")
        self.assertEqual([m["role"] for m in view],
                         ["system", "assistant", "tool"])
        call = view[1]
        self.assertEqual(call["tool_calls"][0]["id"], "c4")
        self.assertIn("summary two",
                      call["tool_calls"][0]["function"]["arguments"])
        # The earlier summary region is gone from the view.
        self.assertNotIn("the summary",
                         json.dumps(call["tool_calls"][0]["function"]))
        self.assertNotIn("the summary", view[2]["content"])

    def test_no_compactions_matches_the_plain_view(self):
        # No compactions: no cutoff fires — the plain unstripped view
        # (the system note still describes the mode in force).
        view = build_run_api_view(_seq_transcript(), [], "sys",
                                  compact_mode="truncate")
        self.assertIn(COMPACT_TOOL_NOTE_TRUNCATE, view[0]["content"])
        transcript = _seq_transcript()
        self.assertEqual([m["role"] for m in view],
                         ["system"] + [m["role"] for m in transcript])
        for entry, message in zip(view[1:], transcript, strict=True):
            self.assertEqual(entry["content"], message["content"])

    def test_unidentifiable_compact_call_keeps_the_plain_view(self):
        # A compaction record with no compact-name call in the
        # transcript (e.g. a record whose compact call was lost):
        # nothing is dropped on a guess — the plain rows survive.
        transcript = [
            {"seq": 1, "role": "user", "content": "early turn"},
            {"seq": 2, "role": "assistant", "content": "",
             "tool_calls": [{"id": "c1", "type": "function",
                             "function": {"name": "read_file",
                                          "arguments": "{}"}}]},
            {"seq": 3, "role": "tool", "tool_call_id": "c1",
             "content": "old result"},
        ]
        compactions = [{"id": 1, "tool_call_ids": ["c1"],
                        "summary": "s", "created": 1.0}]
        view = build_run_api_view(transcript, compactions, "sys",
                                  compact_mode="truncate")
        self.assertEqual([m["role"] for m in view],
                         ["system", "user", "assistant", "tool"])
        self.assertEqual(view[3]["content"], "old result")

    def test_stored_rows_are_never_touched(self):
        transcript = _seq_transcript()
        build_run_api_view(transcript, COMPACTIONS, "sys",
                           compact_mode="truncate")
        self.assertEqual(len(transcript), 8)
        self.assertEqual(transcript[2]["content"], "old result")

    def test_system_note_describes_the_truncate_rules(self):
        view = build_run_api_view([], [], "sys",
                                  compact_mode="truncate")
        self.assertIn(COMPACT_TOOL_NOTE_TRUNCATE, view[0]["content"])
        self.assertNotIn("\n\n" + COMPACT_TOOL_NOTE_PLACEHOLDER,
                         view[0]["content"])
        self.assertNotIn("\n\n" + COMPACT_TOOL_NOTE + "\n",
                         view[0]["content"] + "\n")

    def test_restart_resume_rebuilds_a_byte_identical_view(self):
        # The runner rebuilds the view from the persisted transcript +
        # compactions on EVERY call; the truncate view must be a pure
        # function of those rows (byte-identical across builds — dict
        # equality covers every field the model sees).
        transcript = _seq_transcript()
        first = build_run_api_view(transcript, COMPACTIONS, "sys",
                                   compact_mode="truncate")
        second = build_run_api_view(transcript, COMPACTIONS, "sys",
                                    compact_mode="truncate")
        self.assertEqual(first, second)
        # The compact confirmation row is untouched (protected by the
        # record-before-exists construction): its content is verbatim.
        self.assertEqual(
            [m["content"] for m in second if m.get("tool_call_id") == "c2"],
            ["compacted 1 tool result(s)"])


class SubagentRunnerTruncateTest(SubagentRunnerTemplateMixin,
                                 unittest.TestCase):
    """The ``compactMode=truncate`` mode end to end through a run.

    The record, the eligibility rules, and the other modes are
    unchanged (pinned by the strip and placeholder modules); the run
    behavior pinned here is the truncated view and the note.
    """

    def test_run_in_truncate_mode_drops_the_region_before_the_call(self):
        run = self.new_run()
        settings = SubagentSettings(compact_mode="truncate")
        summary = "Read the marker; it says 'marker content'."
        chat = FakeChat([
            {"content": "", "tool_calls": [
                tool_call("c1", "read_file", {"path": "marker.txt"})]},
            {"content": "", "tool_calls": [
                tool_call("c2", "compact", {"summary": summary})]},
            {"content": "Done.", "tool_calls": [
                tool_call("c3", "subagent_report", REPORT_ARGS)]},
        ])
        result = self.run_it(run["id"], chat, settings=settings)
        self.assertEqual(result.status, STATUS_COMPLETE)
        # The record is identical in shape to the other modes'.
        compactions = self.store.list_subagent_compactions(run["id"])
        self.assertEqual(len(compactions), 1)
        self.assertEqual(compactions[0]["tool_call_ids"], ["c1"])
        self.assertEqual(compactions[0]["summary"], summary)
        # The third call's view is exactly the compact call, its
        # confirmation result, and nothing else from before the call:
        # the task user message, the c1 announce/result, and the c2
        # announce's pre-call siblings are all dropped.
        third_view = chat.calls[2]
        self.assertEqual([m["role"] for m in third_view],
                         ["system", "assistant", "tool"])
        self.assertEqual(third_view[1]["tool_calls"][0]["id"], "c2")
        self.assertIn(summary,
                      third_view[1]["tool_calls"][0]["function"]
                      ["arguments"])
        self.assertEqual(third_view[2]["tool_call_id"], "c2")
        self.assertEqual(third_view[2]["content"],
                         "compacted 1 tool result(s)")
        # The stored transcript stays whole (the view only).
        rows = self.store.list_subagent_messages(run["id"])
        self.assertGreaterEqual(len(rows), 4)
        self.assertEqual(
            [r["content"] for r in rows
             if r.get("tool_call_id") == "c2"][0],
            "compacted 1 tool result(s)")

    def test_run_truncate_system_note_matches_the_mode(self):
        run = self.new_run()
        settings = SubagentSettings(compact_mode="truncate")
        chat = FakeChat([
            {"content": "Done.", "tool_calls": [
                tool_call("c1", "subagent_report", REPORT_ARGS)]},
        ])
        self.run_it(run["id"], chat, settings=settings)
        system = chat.calls[0][0]["content"]
        self.assertIn(COMPACT_TOOL_NOTE_TRUNCATE, system)
        self.assertNotIn("\n\n" + COMPACT_TOOL_NOTE_PLACEHOLDER, system)

    def test_offered_compact_spec_carries_the_truncate_description(self):
        # The spec text the runner offers follows the mode: the
        # truncate description from the shared mode map (the runner
        # builds the default client's spec through compact_spec_for).
        from tools.chat_support.compact import (TOOL_SPEC_DESCRIPTIONS,
                                   compact_spec_for)
        self.assertEqual(compact_spec_for("truncate")["function"]
                         ["description"],
                         TOOL_SPEC_DESCRIPTIONS["truncate"])
        settings = SubagentSettings(compact_mode="truncate")
        self.assertEqual(settings.compact_mode, "truncate")

    def test_from_user_settings_normalizes_truncate(self):
        from ralphman.subagent.settings import SubagentSettings as S
        self.assertEqual(
            S.from_user_settings({"compactMode": "truncate"}).compact_mode,
            "truncate")
        # Unknown values still degrade to strip (the shared resolver).
        self.assertEqual(
            S.from_user_settings({"compactMode": "shred"}).compact_mode,
            "strip")


if __name__ == "__main__":
    unittest.main()
