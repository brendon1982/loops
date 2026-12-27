#!/usr/bin/env python3
"""Compaction + context-pressure tests for :mod:`ralphman.subagent.runner`.

Covers (fake chat_fn only — no network, no real data dir):

* the run-scoped compact tool records through the store API (the
  transcript stays intact, the API view strips) and — under the
  chat-aligned eligibility rule — a second compact succeeds by
  stripping the first confirmation row;
* the API-view builder strips compacted rows;
* context-pressure nudges: the nudge is a PERSISTED user message,
  it may fire again after a successful compact re-arms the guard,
  a failed compact does not re-arm it, and it never fires below the
  threshold or on an unusable window.

The ``compactMode=placeholder`` counterpart lives in
``test_subagent_runner_compaction_placeholder`` (placeholder view vs
strip view are separate cohesive areas). The shared boot helpers live
in ``subagent_runner_helpers.py`` so both files boot the runner
identically.

Run with:  python -m unittest ralphman.tests.subagent.test_subagent_runner_compaction -v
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
from shared.context_pressure import nudge_text  # noqa: E402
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


class SubagentRunnerCompactionTest(SubagentRunnerTemplateMixin,
                                   unittest.TestCase):
    """The run-scoped compact tool and its API-view strip rules."""

    # -- chat-style compaction ------------------------------------------------

    def test_compact_records_run_scoped_and_strips_the_api_view(self):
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
        # The transcript is intact (the compaction never rewrites rows).
        rows = self.store.list_subagent_messages(run["id"])
        tool_ids = [r.get("tool_call_id") for r in rows
                    if r["role"] == "tool"]
        self.assertEqual(tool_ids, ["c1", "c2", "c3"])
        self.assertEqual(
            [r["content"] for r in rows
             if r.get("tool_call_id") == "c2"][0],
            "compacted 1 tool result(s)")
        # The compaction is recorded through the run-scoped API.
        compactions = self.store.list_subagent_compactions(run["id"])
        self.assertEqual(len(compactions), 1)
        self.assertEqual(compactions[0]["summary"], "Read the marker.")
        self.assertEqual(compactions[0]["tool_call_ids"], ["c1"])
        # The chat's own compaction list is untouched.
        self.assertEqual(self.store.list_compactions(self.chat_id), [])
        # The compaction is visible from the THIRD call on: its API
        # view strips the compacted result (and the empty assistant
        # message that only carried the call), leaving the compact
        # confirmation as the only tool result.
        third_call = chat.calls[2]
        view_ids = [m.get("tool_call_id") for m in third_call
                    if m.get("role") == "tool"]
        self.assertEqual(view_ids, ["c2"])

    def test_second_compact_strips_the_first_confirmation_row(self):
        # Eligibility is identical to the chat's: the first compact's
        # confirmation row is an ordinary tool result to the second
        # compact, so the second compact SUCCEEDS and strips it. The
        # first compact's summary survives in its call's ARGUMENTS,
        # which the strip rules never touch.
        run = self.new_run()
        chat = FakeChat([
            {"content": "", "tool_calls": [
                tool_call("c1", "read_file", {"path": "marker.txt"})]},
            {"content": "", "tool_calls": [
                tool_call("c2", "compact", {"summary": "Read marker."})]},
            {"content": "", "tool_calls": [
                tool_call("c3", "compact", {"summary": "Again."})]},
            {"content": "Done.", "tool_calls": [
                tool_call("c4", "subagent_report", REPORT_ARGS)]},
        ])
        result = self.run_it(run["id"], chat)
        self.assertEqual(result.status, STATUS_COMPLETE)
        # The second compact's confirmation reports success.
        rows = self.store.list_subagent_messages(run["id"])
        third = [r["content"] for r in rows
                 if r.get("tool_call_id") == "c3"][0]
        self.assertEqual(third, "compacted 1 tool result(s)")
        # The second record carries the first confirmation's id; the
        # transcript rows all remain (the strip is API-view only).
        compactions = self.store.list_subagent_compactions(run["id"])
        self.assertEqual(len(compactions), 2)
        self.assertEqual(compactions[0]["tool_call_ids"], ["c1"])
        self.assertEqual(compactions[1]["tool_call_ids"], ["c2"])
        self.assertEqual(
            [r.get("tool_call_id") for r in rows if r["role"] == "tool"],
            ["c1", "c2", "c3", "c4"])
        # The rebuilt API view no longer shows the first confirmation
        # row; the second confirmation (the current compact, protected
        # by the record-before-exists construction) does.
        fourth_call = chat.calls[3]
        view_ids = [m.get("tool_call_id") for m in fourth_call
                    if m.get("role") == "tool"]
        self.assertEqual(view_ids, ["c3"])

    def test_build_run_api_view_strips_compacted_rows(self):
        # The view builder strips a compacted tool result and the
        # assistant message whose only call it answered (empty content).
        transcript = [
            {"role": "user", "content": "task"},
            {"role": "assistant", "content": "",
             "tool_calls": [{"id": "c1", "type": "function",
                             "function": {"name": "read_file",
                                          "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "c1", "content": "result"},
        ]
        compactions = [{"tool_call_ids": ["c1"], "summary": "s"}]
        view = build_run_api_view(transcript, compactions, "sys")
        self.assertEqual(view[0]["role"], "system")
        self.assertEqual([m["role"] for m in view], ["system", "user"])

    # -- context-pressure nudges ----------------------------------------------

    def test_nudge_persists_and_rearms_after_compact(self):
        # Window 1000 with a zero response cap puts the budget line at
        # 1000 - 0 - 512 = 488, so every scripted usage (~950) crosses
        # it — while the estimate stays under the hard cliff
        # (1000 - 0 = 1000; anchor ~950 + appended growth < 1000), so
        # the pre-flight check lets every call through. The first
        # nudge fires before call 2 (the view carries call 1's tool
        # result; the suppression rule never applies). Call 2 is the
        # compact — the successful compaction re-arms the guard
        # (nudged=False, last_prompt_tokens=None, which also drops the
        # overflow estimate's anchor). The view then carries the first
        # confirmation's tool result, so the re-crossing nudges again
        # before call 4.
        run = self.new_run()
        settings = SubagentSettings(context_window=1000, max_tokens=0)
        chat = FakeChat([
            {"content": "", "usage": {"prompt_tokens": 950}, "tool_calls": [
                tool_call("c1", "read_file", {"path": "marker.txt"})]},
            {"content": "", "usage": {"prompt_tokens": 950}, "tool_calls": [
                tool_call("c2", "compact",
                          {"summary": "Read the marker."})]},
            {"content": "", "usage": {"prompt_tokens": 960}, "tool_calls": [
                tool_call("c3", "read_file", {"path": "marker.txt"})]},
            {"content": "Done.", "usage": {"prompt_tokens": 970},
             "tool_calls": [
                 tool_call("c4", "subagent_report", REPORT_ARGS)]},
        ])
        result = self.run_it(run["id"], chat, settings=settings)
        self.assertEqual(result.status, STATUS_COMPLETE)
        # Two nudge user messages persisted in the transcript.
        rows = self.store.list_subagent_messages(run["id"])
        nudges = [r["content"] for r in rows
                  if r["role"] == "user"
                  and r["content"].startswith("Context has roughly")]
        self.assertEqual(len(nudges), 2)
        # Room is floored at 0 (both prompts are past the line).
        self.assertEqual(nudges[0], nudge_text(0))
        self.assertEqual(nudges[1], nudge_text(0))
        # The first nudge rode into call 2 (the call right after it
        # fired, last message): the persisted transcript rebuilds it.
        second_view = chat.calls[1]
        self.assertEqual(second_view[-1]["role"], "user")
        self.assertEqual(second_view[-1]["content"], nudge_text(0))
        # The second nudge appears in the call AFTER it fired (call 4):
        # the successful compact re-armed the guard, and the view is
        # rebuilt from the persisted transcript every iteration.
        fourth_view = chat.calls[3]
        self.assertEqual(fourth_view[-1]["role"], "user")
        self.assertEqual(fourth_view[-1]["content"], nudge_text(0))

    def test_no_nudge_below_budget_line(self):
        run = self.new_run()
        # A huge window and a big response cap keep the trigger line far
        # above the scripted usage: the nudge never fires.
        settings = SubagentSettings(context_window=128000, max_tokens=16384)
        chat = FakeChat([
            {"content": "", "usage": {"prompt_tokens": 30}, "tool_calls": [
                tool_call("c1", "read_file", {"path": "marker.txt"})]},
            {"content": "Done.", "usage": {"prompt_tokens": 30},
             "tool_calls": [
                 tool_call("c2", "subagent_report", REPORT_ARGS)]},
        ])
        result = self.run_it(run["id"], chat, settings=settings)
        self.assertEqual(result.status, STATUS_COMPLETE)
        rows = self.store.list_subagent_messages(run["id"])
        self.assertEqual(
            [r for r in rows if r["role"] == "user"
             and r["content"].startswith("Context has roughly")], [])

    def test_nudge_not_rearmed_by_a_failed_compact(self):
        # Usage crosses on the first call, but nothing is compactable
        # yet (no tool results in the view), so the nudge stays
        # suppressed-but-due. Call 1 creates a tool result, so the
        # nudge fires before call 2; call 2's compact FAILS (an empty
        # summary -> ``error:``); call 3's usage crosses again but the
        # guard is NOT re-armed by the failure — no second nudge ever
        # fires. Window 1000 / zero cap: the line is 488 (every usage
        # crosses) while the estimate stays under the hard cliff of
        # 1000, so the pre-flight check lets every call through. The
        # nudge's room text still computes against the last OBSERVED
        # prompt (950 from call 1, floored to 0) because the check runs
        # before call 2's usage is seen.
        run = self.new_run()
        settings = SubagentSettings(context_window=1000, max_tokens=0)
        chat = FakeChat([
            {"content": "", "usage": {"prompt_tokens": 950},
             "tool_calls": [
                 tool_call("c1", "read_file", {"path": "marker.txt"})]},
            {"content": "", "usage": {"prompt_tokens": 955}, "tool_calls": [
                tool_call("c2", "compact", {"summary": " "})]},
            {"content": "", "usage": {"prompt_tokens": 960}, "tool_calls": [
                tool_call("c3", "read_file", {"path": "marker.txt"})]},
            {"content": "Done.", "usage": {"prompt_tokens": 965},
             "tool_calls": [
                 tool_call("c4", "subagent_report", REPORT_ARGS)]},
        ])
        result = self.run_it(run["id"], chat, settings=settings)
        self.assertEqual(result.status, STATUS_COMPLETE)
        rows = self.store.list_subagent_messages(run["id"])
        # The failed compact's result is an error, not a confirmation.
        second = [r["content"] for r in rows
                  if r.get("tool_call_id") == "c2"][0]
        self.assertTrue(second.startswith("error:"), second)
        # Exactly one nudge fired (the re-arm is for successful
        # compacts only); it is not repeated after the failure. The
        # nudge carries the room computed against the last OBSERVED
        # prompt (95 from call 1, floored to 0) because the check runs
        # before call 2's usage is seen.
        nudges = [r for r in rows if r["role"] == "user"
                  and r["content"].startswith("Context has roughly")]
        self.assertEqual(len(nudges), 1)
        self.assertEqual(nudges[0]["content"], nudge_text(0))

    def test_no_nudge_without_usable_window(self):
        # A zero/negative window makes the budget unusable: even huge
        # usage never nudges.
        run = self.new_run()
        settings = SubagentSettings(context_window=0)
        chat = FakeChat([
            {"content": "", "usage": {"prompt_tokens": 95}, "tool_calls": [
                tool_call("c1", "read_file", {"path": "marker.txt"})]},
            {"content": "Done.", "usage": {"prompt_tokens": 95},
             "tool_calls": [
                 tool_call("c2", "subagent_report", REPORT_ARGS)]},
        ])
        result = self.run_it(run["id"], chat, settings=settings)
        self.assertEqual(result.status, STATUS_COMPLETE)
        rows = self.store.list_subagent_messages(run["id"])
        self.assertEqual(
            [r for r in rows if r["role"] == "user"
             and r["content"].startswith("Context has roughly")], [])


if __name__ == "__main__":
    unittest.main()
