#!/usr/bin/env python3
"""Placeholder-mode compaction tests for :mod:`ralphman.subagent.runner`.

The ``compactMode=placeholder`` counterpart of
``test_subagent_runner_compaction`` (the strip-mode compact tool and
the context-pressure nudges): placeholder mode changes only the API
view and the offered spec's description text — the record, the
eligibility rules, and strip mode itself are unchanged.

Covers (fake chat_fn only — no network, no real data dir):

* the view-builder invariants: every row keeps its place, the stripped
  row carries the pointer placeholder (never the summary), assistant
  ``tool_calls`` stay intact, and the view is a pure function of the
  persisted rows (restart-resume rebuilds a byte-identical view);
* the end-to-end run behavior: the record shape matches strip mode,
  the mode-selected system note rides the system message, and the
  default settings still resolve strip;
* the ``compactMode`` setting normalization.

Extracted from the former monolithic ``test_subagent_runner_compaction``
(placeholder view vs strip view are separate cohesive areas). The
shared boot helpers live in ``subagent_runner_helpers.py`` so both
files boot the runner identically.

Run with:  python -m unittest ralphman.tests.subagent.test_subagent_runner_compaction_placeholder -v
"""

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
    PLACEHOLDER_CONTENT,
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

_LOOP_TESTS = os.path.join(_HERE, "..", "loop", "tests")
if _LOOP_TESTS not in sys.path:
    sys.path.insert(0, _LOOP_TESTS)
from fakes import FakeChat, tool_call  # noqa: E402

from subagent_runner_helpers import (  # noqa: E402
    REPORT_ARGS,
    SubagentRunnerTemplateMixin,
)


class SubagentRunnerCompactionPlaceholderTest(SubagentRunnerTemplateMixin,
                                               unittest.TestCase):
    """The ``compactMode=placeholder`` view: every row stays in place.

    Placeholder mode changes only the API view and the offered spec's
    description text — the record, the eligibility rules, and strip
    mode itself are unchanged (pinned by the strip-mode class in
    ``test_subagent_runner_compaction``).
    """

    # -- view-builder invariants --------------------------------------------

    def test_placeholder_keeps_every_row_with_pointer_content(self):
        transcript = [
            {"role": "user", "content": "task"},
            {"role": "assistant", "content": "",
             "tool_calls": [{"id": "c1", "type": "function",
                             "function": {"name": "read_file",
                                          "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "c1", "content": "result"},
            {"role": "assistant", "content": "done"},
        ]
        compactions = [{"tool_call_ids": ["c1"], "summary": "s"}]
        view = build_run_api_view(transcript, compactions, "sys",
                                  compact_mode="placeholder")
        # Every transcript row keeps its place (plus the system row);
        # nothing is omitted and no assistant call is edited down.
        self.assertEqual([m["role"] for m in view],
                         ["system", "user", "assistant", "tool",
                          "assistant"])
        self.assertEqual([m.get("tool_call_id") for m in view
                          if m["role"] == "tool"], ["c1"])
        self.assertEqual(view[3]["content"], PLACEHOLDER_CONTENT)
        # The pointer is verbatim: it carries no row-specific payload.
        self.assertEqual(view[3]["content"],
                         "[Earlier tool result replaced by compaction. "
                         "See the compact tool call's summary.]")

    def test_placeholder_keeps_tool_calls_intact(self):
        transcript = [
            {"role": "assistant", "content": "",
             "tool_calls": [
                 {"id": "c1", "type": "function",
                  "function": {"name": "read_file", "arguments": "{}"}},
                 {"id": "c2", "type": "function",
                  "function": {"name": "search_file",
                               "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "c1", "content": "a"},
            {"role": "tool", "tool_call_id": "c2", "content": "b"},
        ]
        compactions = [{"tool_call_ids": ["c1"], "summary": "s"}]
        view = build_run_api_view(transcript, compactions, "sys",
                                  compact_mode="placeholder")
        # The assistant message keeps BOTH calls (pairing is preserved
        # by construction even though only c1's result was stripped).
        self.assertEqual([c["id"] for c in view[1]["tool_calls"]],
                         ["c1", "c2"])

    def test_placeholder_never_embeds_the_summary(self):
        transcript = [
            {"role": "assistant", "content": "",
             "tool_calls": [{"id": "c1", "type": "function",
                             "function": {"name": "read_file",
                                          "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "c1", "content": "result"},
            {"role": "assistant", "content": "",
             "tool_calls": [{"id": "c2", "type": "function",
                             "function": {"name": "search_file",
                                          "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "c2", "content": "other"},
        ]
        summary = "THE-ONLY-PLACE-THE-SUMMARY-LIVES"
        compactions = [{"tool_call_ids": ["c1", "c2"], "summary": summary}]
        view = build_run_api_view(transcript, compactions, "sys",
                                  compact_mode="placeholder")
        # Both stripped rows carry the pointer — the summary appears
        # in NO placeholder row (it survives only in the compact call's
        # own arguments/result, which are not part of this fixture).
        for message in view:
            self.assertNotIn(summary, str(message.get("content") or ""))

    def test_placeholder_system_note_matches_the_mode(self):
        view = build_run_api_view([], [], "sys",
                                  compact_mode="placeholder")
        self.assertIn(COMPACT_TOOL_NOTE_PLACEHOLDER,
                      view[0]["content"])
        self.assertNotIn("\n\n" + COMPACT_TOOL_NOTE + "\n",
                         view[0]["content"] + "\n")
        strip_view = build_run_api_view([], [], "sys")
        self.assertIn("\n\n" + COMPACT_TOOL_NOTE, strip_view[0]["content"])
        self.assertNotIn(COMPACT_TOOL_NOTE_PLACEHOLDER,
                         strip_view[0]["content"])

    def test_placeholder_without_compactions_is_the_plain_view(self):
        transcript = [
            {"role": "user", "content": "task"},
            {"role": "assistant", "content": "done"},
        ]
        view = build_run_api_view(transcript, [], "sys",
                                  compact_mode="placeholder")
        self.assertEqual([m["role"] for m in view],
                         ["system", "user", "assistant"])
        self.assertEqual(view[1]["content"], "task")

    def test_restart_resume_rebuilds_a_byte_identical_view(self):
        # The runner rebuilds the view from the persisted transcript +
        # compactions on EVERY call; the placeholder view must be a
        # pure function of those rows (byte-identical across builds —
        # dict equality covers every field the model sees).
        transcript = [
            {"role": "user", "content": "task"},
            {"role": "assistant", "content": "",
             "tool_calls": [{"id": "c1", "type": "function",
                             "function": {"name": "read_file",
                                          "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "c1", "content": "result"},
            {"role": "assistant", "content": "",
             "tool_calls": [{"id": "c2", "type": "function",
                             "function": {"name": "compact",
                                          "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "c2",
             "content": "compacted 1 tool result(s)"},
            {"role": "assistant", "content": "moving on"},
        ]
        compactions = [{"tool_call_ids": ["c1"], "summary": "s"}]
        first = build_run_api_view(transcript, compactions, "sys",
                                   compact_mode="placeholder")
        second = build_run_api_view(transcript, compactions, "sys",
                                    compact_mode="placeholder")
        self.assertEqual(first, second)
        # The compact confirmation row is untouched (protected by the
        # record-before-exists construction): its content is verbatim.
        self.assertEqual(
            [m["content"] for m in second if m.get("tool_call_id") == "c2"],
            ["compacted 1 tool result(s)"])

    # -- end-to-end run behavior ---------------------------------------------

    def test_run_in_placeholder_mode_keeps_rows_and_pointer(self):
        run = self.new_run()
        settings = SubagentSettings(compact_mode="placeholder")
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
        # The record is identical in shape to strip mode's.
        compactions = self.store.list_subagent_compactions(run["id"])
        self.assertEqual(len(compactions), 1)
        self.assertEqual(compactions[0]["tool_call_ids"], ["c1"])
        self.assertEqual(compactions[0]["summary"], summary)
        # The third call's view keeps EVERY row persisted before it:
        # the stripped c1 result is a pointer (never the summary) and
        # the compact confirmation survives verbatim. (c3's own result
        # cannot appear there — the view is built before the call runs.)
        third_view = chat.calls[2]
        tool_rows = {m.get("tool_call_id"): m["content"] for m in third_view
                     if m.get("role") == "tool"}
        self.assertEqual(set(tool_rows), {"c1", "c2"})
        self.assertEqual(tool_rows["c1"], PLACEHOLDER_CONTENT)
        self.assertEqual(tool_rows["c2"], "compacted 1 tool result(s)")
        for content in tool_rows.values():
            self.assertNotIn(summary, content)
        # The assistant message that issued the compacted call keeps
        # its tool_calls entry intact (pairing preserved).
        compact_announce = [m for m in third_view
                            if m.get("role") == "assistant"
                            and any(c["id"] == "c1"
                                    for c in m.get("tool_calls") or [])]
        self.assertEqual(len(compact_announce), 1)
        self.assertEqual([c["id"] for c in compact_announce[0]["tool_calls"]],
                         ["c1"])
        rows = self.store.list_subagent_messages(run["id"])
        self.assertEqual(
            [r["content"] for r in rows
             if r.get("tool_call_id") == "c2"][0],
            "compacted 1 tool result(s)")

    def test_run_placeholder_system_note_matches_the_mode(self):
        run = self.new_run()
        settings = SubagentSettings(compact_mode="placeholder")
        chat = FakeChat([
            {"content": "Done.", "tool_calls": [
                tool_call("c1", "subagent_report", REPORT_ARGS)]},
        ])
        self.run_it(run["id"], chat, settings=settings)
        system = chat.calls[0][0]["content"]
        self.assertIn(COMPACT_TOOL_NOTE_PLACEHOLDER, system)

    def test_run_default_mode_is_strip_byte_identical(self):
        # The default settings carry strip: the same scripted run as
        # the strip-mode class in ``test_subagent_runner_compaction``,
        # asserting the strip view and strip note on the same call.
        run = self.new_run()
        chat = FakeChat([
            {"content": "", "tool_calls": [
                tool_call("c1", "read_file", {"path": "marker.txt"})]},
            {"content": "", "tool_calls": [
                tool_call("c2", "compact", {"summary": "Read the marker."})]},
            {"content": "Done.", "tool_calls": [
                tool_call("c3", "subagent_report", REPORT_ARGS)]},
        ])
        result = self.run_it(run["id"], chat)
        self.assertEqual(result.status, STATUS_COMPLETE)
        self.assertEqual(SubagentSettings().compact_mode, "strip")
        third_view = chat.calls[2]
        self.assertEqual([m.get("tool_call_id") for m in third_view
                          if m.get("role") == "tool"], ["c2"])
        self.assertIn("\n\n" + COMPACT_TOOL_NOTE,
                      chat.calls[0][0]["content"])
        self.assertNotIn(COMPACT_TOOL_NOTE_PLACEHOLDER,
                         chat.calls[0][0]["content"])

    # -- settings normalization ------------------------------------------------

    def test_from_user_settings_normalizes_compact_mode(self):
        from ralphman.subagent.settings import SubagentSettings as S
        self.assertEqual(
            S.from_user_settings({}).compact_mode, "strip")
        self.assertEqual(
            S.from_user_settings({"compactMode": "placeholder"}).compact_mode,
            "placeholder")
        self.assertEqual(
            S.from_user_settings({"compactMode": "bogus"}).compact_mode,
            "strip")
        self.assertEqual(
            S.from_user_settings({"compactMode": 42}).compact_mode,
            "strip")


if __name__ == "__main__":
    unittest.main()
