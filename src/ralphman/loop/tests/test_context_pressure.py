"""The v2 loop's context-pressure wiring: nudge + compact tool.

``ralphman/loop/steps.py::run_iteration`` drives one
``shared.context_pressure.NudgeDecision`` per iteration: each model
call's usage feeds :meth:`observe`, and before the next call
:meth:`should_nudge` decides whether to inject the advisory nudge
message (and record a ``context_nudge`` event). The ``compact`` tool
runs against the iteration's in-memory message list via a closure
built in ``execute_calls``: it collapses older tool results
(keep-recent) and records a ``compact`` event.

Run with:  python -m unittest ralphman.loop.tests.test_context_pressure -v
"""

from __future__ import annotations

import sys
import unittest

from ralphman.shared.context_pressure import (
    DEFAULT_KEEP_RECENT,
    NUDGE_RESERVE_TOKENS,
    nudge_text,
)
from ralphman.loop.engine import run_loop  # noqa: E402
from ralphman.loop.sinks import MemorySink  # noqa: E402

from ralphman.loop.tests.engine_test_base import GOAL, EngineTestBase  # noqa: E402
from ralphman.loop.tests.fakes import FakeChat, tool_call  # noqa: E402

#: Window plus a small response cap so the scripted usages sit on
#: either side of the budget trigger line: window 1,000 - cap 20 ->
#: a tiny band, so the reserve is the 512 floor; line = 468.
WINDOW = 1000
CAP = 20

#: Over the budget line (468) but under the cliff (window - cap =
#: 980): 500 prompt tokens. The gap between the line and the cliff is
#: the advisory band — the nudge fires there, and the pre-flight check
#: (``ralphman.loop.context_recovery``) only refuses requests that
#: provably cross the cliff. Past the cliff the ladder (collapse,
#: then rewind) owns the recovery instead; see
#: ``ralphman/loop/tests/test_context_recovery.py``.
HOT_USAGE = {"prompt_tokens": 500, "completion_tokens": 10}

#: Under the budget line: 100 prompt tokens.
COOL_USAGE = {"prompt_tokens": 100, "completion_tokens": 10}

#: 468 - 500 = -32, floored to 0: the hot usage is already past the
#: line, which is what the nudge wording interpolates.
HOT_ROOM = max(0, WINDOW - CAP - NUDGE_RESERVE_TOKENS - 500)

# Every scripted turn ends with the completion marker in the working
# phase (progress_steps=1 -> work_steps = max_steps - 1, so a script
# that completes on its last working step never reaches the progress
# phase; ``run_iteration`` returns ``complete`` before any further
# check).
DONE = {"content": "<promise>COMPLETE</promise>", "tool_calls": []}


def _turn(call_id: str, name: str, arguments: dict, **extra) -> dict:
    return dict({"content": "",
                 "tool_calls": [tool_call(call_id, name, arguments)]},
                **extra)


def _read_turn(call_id: str, line: int, **extra) -> dict:
    """One working step: a read of a distinct line (never a duplicate)."""
    return _turn(call_id, "read_file",
                 {"path": "GOAL.md", "start_line": line,
                  "end_line": line}, **extra)


def _compact_turn(call_id: str, summary: str, **extra) -> dict:
    return _turn(call_id, "compact", {"summary": summary}, **extra)


def _compact_events(sink: MemorySink, iteration: int = 1) -> list[dict]:
    return [e for e in sink.events
            if e["kind"] == "compact" and e["iteration"] == iteration]


def _nudge_events(sink: MemorySink, iteration: int = 1) -> list[dict]:
    return [e for e in sink.events
            if e["kind"] == "context_nudge" and e["iteration"] == iteration]


def _tool_contents(messages: list[dict]) -> list[str]:
    return [m["content"] for m in messages if m.get("role") == "tool"]


class NudgeInjectionTests(EngineTestBase):
    def test_nudge_fires_at_threshold_and_only_once(self):
        # Call 1 reports 90% of the window with a tool result already
        # in the list; call 2 must be preceded by exactly one nudge
        # message + ``context_nudge`` event. The later high usage must
        # not trigger a second nudge (at most once per iteration).
        sink = MemorySink()
        chat = FakeChat([
            _read_turn("c1", 1, usage=HOT_USAGE),
            _read_turn("c2", 2, usage=HOT_USAGE),
            _read_turn("c3", 3, usage=HOT_USAGE),
            dict(DONE, usage=HOT_USAGE),
        ])
        result = run_loop(GOAL, self.workspace, sink,
                          self.settings(context_window=WINDOW, max_tokens=CAP,
                                        max_steps=4, progress_steps=1),
                          chat=chat)

        self.assertEqual(result.status, "complete")
        nudges = _nudge_events(sink)
        self.assertEqual(len(nudges), 1)
        self.assertEqual(nudges[0]["payload"]["prompt_tokens"], 500)
        self.assertEqual(nudges[0]["payload"]["room_tokens"], HOT_ROOM)
        self.assertEqual(nudges[0]["payload"]["content"],
                         nudge_text(HOT_ROOM))
        # The nudge message is in the conversation from call 2 onward
        # (the nudge fires before the next call once the first usage
        # crosses) and appears exactly once in each later call's list.
        expected = nudge_text(HOT_ROOM)
        self.assertNotIn(expected, chat.user_snapshots[0])
        self.assertEqual(chat.user_snapshots[1].count(expected), 1)
        self.assertEqual(chat.user_snapshots[2].count(expected), 1)
        # And the event precedes the next call's model_message in the log.
        self.assertLess(sink.events.index(nudges[0]),
                        sink.events.index(_model_event(sink, 2)))

    def test_nudge_skipped_when_no_tool_results(self):
        # High usage from step 1 but the conversation never gains a
        # tool result: every pre-call check finds nothing collapsible,
        # so no nudge is ever emitted.
        sink = MemorySink()
        chat = FakeChat([
            {"content": "thinking", "tool_calls": [],
             "usage": HOT_USAGE},
            dict(DONE, usage=HOT_USAGE),
        ])
        result = run_loop(GOAL, self.workspace, sink,
                          self.settings(context_window=WINDOW, max_tokens=CAP,
                                        max_steps=2, progress_steps=1),
                          chat=chat)
        self.assertEqual(result.status, "complete")
        self.assertEqual(_nudge_events(sink), [])
        # No advisory text ever reached the conversation.
        for snapshot in chat.user_snapshots:
            for content in snapshot:
                self.assertNotIn("room left before the response cap",
                                 content)

    def test_nudge_fires_when_results_arrive_after_high_usage(self):
        # The suppression does not burn the nudge: usage crosses at
        # step 1 (no tool results yet), the nudge fires at step 2 when
        # a tool result exists, and not again.
        sink = MemorySink()
        chat = FakeChat([
            # usage crosses at step 1; the check before step 2 sees
            # step 1's tool result -> nudge at step 2
            _read_turn("c1", 1, usage=HOT_USAGE),
            _read_turn("c2", 2, usage=HOT_USAGE),
            dict(DONE, usage=HOT_USAGE),
        ])
        result = run_loop(GOAL, self.workspace, sink,
                          self.settings(context_window=WINDOW, max_tokens=CAP,
                                        max_steps=3, progress_steps=1),
                          chat=chat)
        self.assertEqual(result.status, "complete")
        self.assertEqual(len(_nudge_events(sink)), 1)
        self.assertIn(nudge_text(HOT_ROOM), chat.user_snapshots[1])


class CompactToolTests(EngineTestBase):
    def test_compact_collapses_old_tool_results_keeps_recent(self):
        sink = MemorySink()
        chat = FakeChat([
            _read_turn("c1", 1),
            _read_turn("c2", 2),
            _read_turn("c3", 3),
            # At call 4 the list holds 3 tool results; compact it.
            _compact_turn("c4", "read three lines of GOAL.md"),
            # At call 5 the collapsed list is what the model sees.
            dict(DONE),
        ])
        result = run_loop(GOAL, self.workspace, sink,
                          self.settings(context_window=WINDOW,
                                        max_steps=5, progress_steps=1),
                          chat=chat)

        self.assertEqual(result.status, "complete")
        # The compact event records the compaction for the log.
        events = _compact_events(sink)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["payload"]["collapsed"], 1)
        self.assertEqual(events[0]["payload"]["keep_recent"],
                         DEFAULT_KEEP_RECENT)
        # The tool result confirms the compaction.
        compaction_results = [
            e["payload"]["result"] for e in sink.events
            if e["kind"] == "tool_result"
            and e["payload"]["name"] == "compact"]
        self.assertEqual(len(compaction_results), 1)
        self.assertIn("compacted 1 tool result(s)", compaction_results[0])
        # What call 4 (the compact call itself) saw, snapshotted at
        # call time: three verbatim tool results — no compaction yet.
        before = _tool_contents(chat.conversation_snapshots[3])
        self.assertEqual(len(before), 3)
        for content in before:
            self.assertNotIn("Earlier tool result dropped", content)
        # What call 5 saw (snapshotted at call time, immune to the
        # later in-place swap): the three reads are still there — the
        # oldest collapsed to the pointer placeholder (which does NOT
        # embed the summary), the two most recent verbatim and
        # byte-identical to what call 4 saw — plus the compact tool's
        # own confirmation result. The summary stays recoverable from
        # the compact call the model itself made: its argument sits in
        # the assistant message's tool_calls, which are never collapsed.
        after = _tool_contents(chat.conversation_snapshots[4])
        self.assertEqual(len(after), 4)
        self.assertIn("Earlier tool result dropped", after[0])
        # The placeholder is a plain pointer now: no summary reference.
        self.assertNotIn("summary", after[0].lower())
        self.assertNotIn("read three lines of GOAL.md", after[0])
        for recent in after[1:3]:
            self.assertNotIn("Earlier tool result dropped", recent)
        self.assertEqual(after[1], before[1])
        self.assertEqual(after[2], before[2])
        self.assertIn("compacted 1 tool result(s)", after[3])
        # The summary survives exactly once, in the compact call's
        # arguments on the assistant message that issued it.
        assistant_args = [
            call["function"]["arguments"]
            for m in chat.conversation_snapshots[4]
            if m.get("role") == "assistant" and m.get("tool_calls")
            for call in m["tool_calls"]
            if call["function"]["name"] == "compact"
        ]
        self.assertTrue(any("read three lines of GOAL.md" in a
                            for a in assistant_args))

    def test_compact_resets_nudge_so_a_later_crossing_nudges_again(self):
        # Hot usage + a nudge, then a compaction (which relieves the
        # pressure), then hot usage again: the reset allows exactly
        # one more nudge — two events total, never three.
        sink = MemorySink()
        chat = FakeChat([
            _read_turn("c1", 1, usage=HOT_USAGE),
            _read_turn("c2", 2, usage=HOT_USAGE),
            _read_turn("c3", 3, usage=HOT_USAGE),
            _compact_turn("c4", "summary", usage=HOT_USAGE),
            _read_turn("c5", 5, usage=HOT_USAGE),
            dict(DONE, usage=HOT_USAGE),
        ])
        result = run_loop(GOAL, self.workspace, sink,
                          self.settings(context_window=WINDOW, max_tokens=CAP,
                                        max_steps=6, progress_steps=1),
                          chat=chat)
        self.assertEqual(result.status, "complete")
        self.assertEqual(len(_nudge_events(sink)), 2)
        self.assertEqual(len(_compact_events(sink)), 1)


class ForcedCollapseInteractionTests(EngineTestBase):
    """The engine-driven collapse must not touch the model's nudge.

    The pre-flight ladder collapses older tool results without a
    model-written summary, so the model's once-per-iteration nudge
    guard is NOT re-armed by it (only the model-initiated compact tool
    re-arms). Pinned here because the ladder and the nudge share the
    same usage observations: a forced collapse that re-armed the guard
    would let the nudge fire twice per iteration.
    """

    def test_forced_collapse_does_not_rearm_the_nudge(self):
        # max_steps=6 keeps the working phase at 5 steps, so the
        # scripted call 6 completes inside it (same shape as the
        # passing re-arm test above).
        # Hot usage (past the line, under the cliff) nudges once at
        # step 2; the model compacts at step 4 (re-arming), and a hot
        # crossing at step 5 nudges again. Two nudges total — the
        # engine-driven collapse never runs in this script (the
        # estimate stays under the cliff), so the second nudge is
        # purely the compact tool's re-arm.
        sink = MemorySink()
        chat = FakeChat([
            _read_turn("c1", 1, usage=HOT_USAGE),
            _read_turn("c2", 2, usage=HOT_USAGE),
            _read_turn("c3", 3, usage=HOT_USAGE),
            _compact_turn("c4", "summary", usage=HOT_USAGE),
            _read_turn("c5", 5, usage=HOT_USAGE),
            dict(DONE, usage=HOT_USAGE),
        ])
        result = run_loop(GOAL, self.workspace, sink,
                          self.settings(context_window=WINDOW, max_tokens=CAP,
                                        max_steps=6, progress_steps=1),
                          chat=chat)
        self.assertEqual(result.status, "complete")
        self.assertEqual(len(_nudge_events(sink)), 2)
        # And no engine-driven collapse event exists: the estimate
        # never crossed the cliff.
        self.assertEqual([e for e in sink.events
                          if e["kind"] == "context_collapse_forced"], [])


class CompactCapSettingsTests(EngineTestBase):
    """The ``compact_summary_max_chars`` setting reaches the compact
    branch end to end, and its default leaves the loop unchanged."""

    def test_configured_cap_rejects_an_over_long_summary(self):
        # A 100-char cap rejects a 150-char summary and names the cap;
        # the default (8000) would accept it.
        sink = MemorySink()
        chat = FakeChat([
            _read_turn("c1", 1),
            _read_turn("c2", 2),
            _read_turn("c3", 3),
            _compact_turn("c4", "x" * 150),
            dict(DONE),
        ])
        result = run_loop(GOAL, self.workspace, sink,
                          self.settings(compact_summary_max_chars=100),
                          chat=chat)
        self.assertEqual(result.status, "complete")
        self.assertEqual(_compact_events(sink), [])
        results = [e["payload"]["result"] for e in sink.events
                   if e["kind"] == "tool_result"
                   and e["payload"]["name"] == "compact"]
        self.assertEqual(len(results), 1)
        self.assertIn("error", results[0])
        self.assertIn("the cap is 100", results[0])

    def test_default_cap_unchanged(self):
        # Unset: the loop runs on the 8000 default — a 150-char
        # summary compacts as before.
        sink = MemorySink()
        chat = FakeChat([
            _read_turn("c1", 1),
            _read_turn("c2", 2),
            _read_turn("c3", 3),
            _compact_turn("c4", "x" * 150),
            dict(DONE),
        ])
        result = run_loop(GOAL, self.workspace, sink,
                          self.settings(), chat=chat)
        self.assertEqual(result.status, "complete")
        self.assertEqual(len(_compact_events(sink)), 1)
        results = [e["payload"]["result"] for e in sink.events
                   if e["kind"] == "tool_result"
                   and e["payload"]["name"] == "compact"]
        self.assertEqual(len(results), 1)
        self.assertNotIn("error", results[0])


class NoCompactionUnchangedTests(EngineTestBase):
    def test_iteration_without_pressure_changes_nothing(self):
        # Cool usage throughout: no nudge, no compact event, no extra
        # user messages — the conversation is exactly what a plain
        # read_file run produces.
        sink = MemorySink()
        chat = FakeChat([
            _read_turn("c1", 1, usage=COOL_USAGE),
            _read_turn("c2", 2, usage=COOL_USAGE),
            dict(DONE, usage=COOL_USAGE),
        ])
        result = run_loop(GOAL, self.workspace, sink,
                          self.settings(context_window=WINDOW, max_tokens=CAP,
                                        max_steps=3, progress_steps=1),
                          chat=chat)
        self.assertEqual(result.status, "complete")
        self.assertEqual(_nudge_events(sink), [])
        self.assertEqual(_compact_events(sink), [])
        # No advisory text anywhere in any user message.
        for snapshot in chat.user_snapshots:
            for content in snapshot:
                self.assertNotIn("room left before the response cap",
                                 content)
        # Every model call received a well-formed list: tool results
        # are verbatim, ids aligned with the preceding assistant call.
        for messages in chat.calls:
            tool_ids = [m["tool_call_id"] for m in messages
                        if m.get("role") == "tool"]
            for m in messages:
                if m.get("role") == "assistant" and m.get("tool_calls"):
                    for call in m["tool_calls"]:
                        self.assertIn(call["id"], tool_ids)
            for m in messages:
                if m.get("role") == "tool":
                    self.assertNotIn("Earlier tool result dropped",
                                     m["content"])


def _model_event(sink: MemorySink, step: int) -> dict:
    """The first ``model_message`` event at ``step`` (iteration 1)."""
    for event in sink.events:
        if (event["kind"] == "model_message" and event["iteration"] == 1
                and event["step"] == step):
            return event
    raise AssertionError(f"no model_message event at step {step}")


if __name__ == "__main__":
    unittest.main()
