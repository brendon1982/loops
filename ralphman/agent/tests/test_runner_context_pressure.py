"""The agent runner's context-pressure wiring: nudge + compact tool.

``ralphman/agent/runner.py::run_agent`` owns one
``shared.context_pressure.NudgeDecision`` per run and feeds it through
``_run_iteration``: each model call's usage feeds ``observe``, and
before the next call ``should_nudge`` decides whether to inject the
advisory nudge message (and record a ``context_nudge`` event). The
``compact`` tool (registered in ``tools/review_registry.py``) runs
against the run's in-memory message list via a closure built in
``_execute_calls``: it collapses older tool results (keep-recent),
resets the nudge state, and records a ``compact`` event.

Mirrors the v2 loop's coverage in
``ralphman/loop/tests/test_context_pressure.py``.

Run with:  python -m unittest ralphman.agent.tests.test_runner_context_pressure -v
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "..", ".."))

from shared.context_pressure import (  # noqa: E402
    DEFAULT_KEEP_RECENT,
    nudge_text,
)

from ralphman.agent.runner import COMPACT_TOOL_NOTE  # noqa: E402
from ralphman.loop.sinks import MemorySink  # noqa: E402

from ralphman.loop.tests.fakes import FakeChat, tool_call  # noqa: E402

from ralphman.agent.tests.runner_test_base import (  # noqa: E402
    INSTRUCTIONS, RunnerTestBase,
)

#: Small window so the scripted usage lands above the threshold
#: (``compact_at_percent`` defaults to 80).
WINDOW = 1000

#: 90% of the window — above the default threshold.
HOT_USAGE = {"prompt_tokens": 900, "completion_tokens": 10}

#: 10% of the window — below the default threshold.
COOL_USAGE = {"prompt_tokens": 100, "completion_tokens": 10}


def _turn(call_id: str, name: str, arguments: dict, **extra) -> dict:
    return dict({"content": "",
                 "tool_calls": [tool_call(call_id, name, arguments)]},
                **extra)


def _read_turn(call_id: str, path: str, **extra) -> dict:
    """One working step: a read of a distinct path (a distinct tool
    result even though the reads all fail — the result still lands in
    the conversation, which is what the nudge and compact look at)."""
    return _turn(call_id, "read_file", {"path": path}, **extra)


def _compact_turn(call_id: str, summary: str, **extra) -> dict:
    return _turn(call_id, "compact", {"summary": summary}, **extra)


def _done(**extra) -> dict:
    return dict({"content": "done", "tool_calls": []}, **extra)


def _nudge_events(sink: MemorySink) -> list[dict]:
    return [e for e in sink.events if e["kind"] == "context_nudge"]


def _compact_events(sink: MemorySink) -> list[dict]:
    return [e for e in sink.events if e["kind"] == "compact"]


def _tool_contents(messages: list[dict]) -> list[str]:
    return [m["content"] for m in messages if m.get("role") == "tool"]


class NudgeInjectionTests(RunnerTestBase):
    def test_nudge_fires_at_threshold_and_only_once(self):
        # Call 1 reports 90% of the window with a tool result already
        # in the list; call 2 must be preceded by exactly one nudge
        # message + ``context_nudge`` event. Later high usage must not
        # trigger a second nudge (the guard is once per run).
        sink = MemorySink()
        chat = FakeChat([
            _read_turn("c1", "a.txt", usage=HOT_USAGE),
            _read_turn("c2", "b.txt", usage=HOT_USAGE),
            _done(usage=HOT_USAGE),
        ])
        result = self.run_agent(
            chat, sink, settings=self.settings(context_window=WINDOW))

        self.assertEqual(result.status, "complete")
        nudges = _nudge_events(sink)
        self.assertEqual(len(nudges), 1)
        self.assertEqual(nudges[0]["payload"]["percent"], 90)
        self.assertEqual(nudges[0]["payload"]["content"], nudge_text(90))
        # The nudge message is in the conversation from call 2 onward
        # and appears exactly once in each later call's list.
        expected = nudge_text(90)
        self.assertNotIn(expected, chat.user_snapshots[0])
        self.assertEqual(chat.user_snapshots[1].count(expected), 1)
        # And the event precedes the next call's model_message in the
        # log (diagnosability: the message log shows the nudge before
        # the model reply that saw it).
        next_model = [e for e in sink.events
                      if e["kind"] == "model_message" and e["step"] == 2]
        self.assertEqual(len(next_model), 1)
        self.assertLess(sink.events.index(nudges[0]),
                        sink.events.index(next_model[0]))

    def test_nudge_is_once_per_run_across_iterations(self):
        # The guard is once-per-run, not once-per-iteration: iteration
        # 1 nudges at its step 2; iteration 2 starts with a fresh
        # message list (no tool results), but by its step 2 the read
        # result makes the list compactable and usage is still hot —
        # the shared NudgeDecision must refuse a second nudge.
        sink = MemorySink()
        chat = FakeChat([
            # Iteration 1 (step cap 2): step 1 reads with hot usage;
            # step 2's pre-call check finds a tool result and nudges.
            # The turn's read is step 2's own work, so the iteration
            # ends at the step cap right after the nudge.
            _read_turn("c1", "a.txt", usage=HOT_USAGE),
            _read_turn("c2", "b.txt", usage=HOT_USAGE),
            # Iteration 2 (fresh list): step 1's pre-call check finds
            # no tool results yet (suppressed, not consumed); step 2's
            # check sees the read result and the still-hot last known
            # percent — but the run already nudged, so no second one.
            _read_turn("c3", "c.txt", usage=HOT_USAGE),
            _done(usage=HOT_USAGE),
        ])
        result = self.run_agent(
            chat, sink,
            settings=self.settings(context_window=WINDOW,
                                   max_iterations=2, max_steps=2))

        self.assertEqual(result.status, "complete")
        nudges = _nudge_events(sink)
        self.assertEqual(len(nudges), 1)
        self.assertEqual(nudges[0]["iteration"], 1)

    def test_nudge_skipped_when_no_tool_results(self):
        # High usage from step 1 but the conversation never gains a
        # tool result: every pre-call check finds nothing compactable,
        # so no nudge is ever emitted.
        sink = MemorySink()
        chat = FakeChat([
            {"content": "thinking", "tool_calls": [],
             "usage": HOT_USAGE},
            _done(usage=HOT_USAGE),
        ])
        result = self.run_agent(
            chat, sink, settings=self.settings(context_window=WINDOW))

        self.assertEqual(result.status, "complete")
        self.assertEqual(_nudge_events(sink), [])
        # No advisory text ever reached the conversation.
        for snapshot in chat.user_snapshots:
            for content in snapshot:
                self.assertNotIn("Context is at", content)

    def test_nudge_fires_when_results_arrive_after_high_usage(self):
        # The suppression does not burn the nudge: usage crosses at
        # step 1 (no tool results yet), the nudge fires at step 2 when
        # a tool result exists, and not again.
        sink = MemorySink()
        chat = FakeChat([
            _read_turn("c1", "a.txt", usage=HOT_USAGE),
            _read_turn("c2", "b.txt", usage=HOT_USAGE),
            _done(usage=HOT_USAGE),
        ])
        result = self.run_agent(
            chat, sink, settings=self.settings(context_window=WINDOW))

        self.assertEqual(result.status, "complete")
        self.assertEqual(len(_nudge_events(sink)), 1)
        self.assertIn(nudge_text(90), chat.user_snapshots[1])


class CompactToolTests(RunnerTestBase):
    def test_compact_collapses_old_tool_results_keeps_recent(self):
        sink = MemorySink()
        chat = FakeChat([
            _read_turn("c1", "a.txt"),
            _read_turn("c2", "b.txt"),
            _read_turn("c3", "c.txt"),
            # At call 4 the list holds 3 tool results; compact it.
            _compact_turn("c4", "read three files"),
            # At call 5 the collapsed list is what the model sees.
            _done(),
        ])
        result = self.run_agent(
            chat, sink, settings=self.settings(context_window=WINDOW))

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
        # oldest collapsed to a placeholder carrying the summary, the
        # two most recent verbatim and byte-identical to what call 4
        # saw — plus the compact tool's own confirmation result.
        after = _tool_contents(chat.conversation_snapshots[4])
        self.assertEqual(len(after), 4)
        self.assertIn("Earlier tool result dropped", after[0])
        self.assertIn("read three files", after[0])
        for recent in after[1:3]:
            self.assertNotIn("Earlier tool result dropped", recent)
        self.assertEqual(after[1], before[1])
        self.assertEqual(after[2], before[2])
        self.assertIn("compacted 1 tool result(s)", after[3])
        # Every model call received a well-formed list: tool results
        # stay aligned with the preceding assistant call's ids.
        for messages in chat.calls:
            tool_ids = [m["tool_call_id"] for m in messages
                        if m.get("role") == "tool"]
            for m in messages:
                if m.get("role") == "assistant" and m.get("tool_calls"):
                    for call in m["tool_calls"]:
                        self.assertIn(call["id"], tool_ids)

    def test_compact_resets_nudge_so_a_later_crossing_nudges_again(self):
        # Hot usage + a nudge, then a compaction (which relieves the
        # pressure), then hot usage again: the reset allows exactly
        # one more nudge — two events total, never three.
        sink = MemorySink()
        chat = FakeChat([
            _read_turn("c1", "a.txt", usage=HOT_USAGE),
            _read_turn("c2", "b.txt", usage=HOT_USAGE),
            _read_turn("c3", "c.txt", usage=HOT_USAGE),
            _compact_turn("c4", "summary", usage=HOT_USAGE),
            _read_turn("c5", "d.txt", usage=HOT_USAGE),
            _done(usage=HOT_USAGE),
        ])
        result = self.run_agent(
            chat, sink, settings=self.settings(context_window=WINDOW))

        self.assertEqual(result.status, "complete")
        self.assertEqual(len(_nudge_events(sink)), 2)
        self.assertEqual(len(_compact_events(sink)), 1)

    def test_compact_without_enough_results_collapses_nothing(self):
        # Two tool results (== keep_recent): the compact call runs but
        # nothing is collapsed — no compact event, a zero-count tool
        # result, and the conversation is unchanged.
        sink = MemorySink()
        chat = FakeChat([
            _read_turn("c1", "a.txt"),
            _read_turn("c2", "b.txt"),
            _compact_turn("c3", "summary"),
            _done(),
        ])
        result = self.run_agent(
            chat, sink, settings=self.settings(context_window=WINDOW))

        self.assertEqual(result.status, "complete")
        self.assertEqual(_compact_events(sink), [])
        compaction_results = [
            e["payload"]["result"] for e in sink.events
            if e["kind"] == "tool_result"
            and e["payload"]["name"] == "compact"]
        self.assertEqual(len(compaction_results), 1)
        self.assertIn("compacted 0 tool result(s)", compaction_results[0])
        for content in _tool_contents(chat.calls[-1]):
            self.assertNotIn("Earlier tool result dropped", content)


class SystemPromptNoteTests(RunnerTestBase):
    def test_prompt_carries_the_compact_tool_note(self):
        # The note rides on every system prompt so the model knows the
        # tool exists even when the instruction text is user-configured.
        sink = MemorySink()
        chat = FakeChat([_done()])
        self.run_agent(chat, sink)
        event = sink.find("system_prompt")
        self.assertIsNotNone(event)
        self.assertIn(COMPACT_TOOL_NOTE, event["payload"]["content"])
        self.assertIn(INSTRUCTIONS, event["payload"]["content"])


class NoCompactionUnchangedTests(RunnerTestBase):
    def test_run_without_pressure_changes_nothing(self):
        # Cool usage throughout: no nudge, no compact event, no extra
        # user messages — the conversation is exactly what a plain
        # read_file run produces.
        sink = MemorySink()
        chat = FakeChat([
            _read_turn("c1", "a.txt", usage=COOL_USAGE),
            _read_turn("c2", "b.txt", usage=COOL_USAGE),
            _done(usage=COOL_USAGE),
        ])
        result = self.run_agent(
            chat, sink, settings=self.settings(context_window=WINDOW))

        self.assertEqual(result.status, "complete")
        self.assertEqual(_nudge_events(sink), [])
        self.assertEqual(_compact_events(sink), [])
        self.assertEqual(len(chat.user_snapshots), 3)
        for snapshot in chat.user_snapshots:
            # The only user message is the initial "Begin" prompt.
            self.assertEqual(len(snapshot), 1)
            self.assertNotIn("Context is at", snapshot[0])


if __name__ == "__main__":
    pass
