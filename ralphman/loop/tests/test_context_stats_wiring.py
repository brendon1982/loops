"""The loop's ``context_window_stats`` tool wiring.

The default chat path offers the shared spec (``shared.context_stats``)
and ``ralphman.loop.tool_calls.execute_calls`` dispatches a call
against the iteration's live context state: the settings trio, the
iteration's :class:`NudgeDecision`, and the SAME pre-flight estimate
:class:`ralphman.loop.context_recovery.ContextRecovery` computes — so
the reported figure can never disagree with a refusal decision (the
no-disagreement property pinned below). The duplicate ladder never
fires on the tool: an identical repeated stats call is legitimate.

Run with:  python -m unittest ralphman.loop.tests.test_context_stats_wiring -v
"""

from __future__ import annotations

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "..", ".."))

from shared.context_pressure import (  # noqa: E402
    NUDGE_RESERVE_TOKENS,
    message_tokens,
    trigger_line,
)
from shared.context_stats import (  # noqa: E402
    CONTEXT_WINDOW_STATS_TOOL_NAME,
)
from shared.network_guard import setUpModule, tearDownModule  # noqa: F401,E402
from ralphman.loop.engine import run_loop  # noqa: E402
from ralphman.loop.sinks import MemorySink  # noqa: E402

from ralphman.loop.tests.engine_test_base import GOAL, EngineTestBase  # noqa: E402
from ralphman.loop.tests.fakes import FakeChat, tool_call  # noqa: E402

#: The budget the stats tests drive: window 1,000 - cap 20 gives the
#: cliff at 980; the fixed-reserve trigger line is 468. The anchor
#: usages below stay under that line: a fired nudge would inject a
#: user message into the estimated span and make the arithmetic
#: composition-dependent (the estimate is anchored at the observation,
#: so the nudge lands before the anchor moves).
WINDOW = 1000
CAP = 20
CLIFF = WINDOW - CAP

#: One line of GOAL.md's text (under 4 chars, so the read_file result
#: carries exactly 0 rough tokens — hand-computable arithmetic).
SHORT_LINE = "go"

DONE = {"content": "<promise>COMPLETE</promise>", "tool_calls": []}


def _read_turn(call_id: str, usage=None) -> dict:
    return dict({"content": "",
                 "tool_calls": [tool_call(
                     call_id, "read_file",
                     {"path": "GOAL.md", "start_line": 1,
                      "end_line": 1})]},
                **({"usage": usage} if usage is not None else {}))


def _stats_turn(call_id: str, **extra) -> dict:
    return dict({"content": "",
                 "tool_calls": [tool_call(call_id,
                                          CONTEXT_WINDOW_STATS_TOOL_NAME,
                                          {})]}, **extra)


def _stats_results(sink: MemorySink) -> list[dict]:
    """Every parsed ``context_window_stats`` tool result, in order."""
    return [json.loads(e["payload"]["result"])
            for e in sink.events
            if e["kind"] == "tool_result"
            and e["payload"]["name"] == CONTEXT_WINDOW_STATS_TOOL_NAME]


def _settings_for(test: EngineTestBase, **overrides):
    return test.settings(context_window=WINDOW, max_tokens=CAP, **overrides)


class StatsToolOfferedTests(EngineTestBase):
    def test_default_chat_offers_and_dispatches_the_stats_tool(self):
        """The engine-level run proves the spec reached the provider:
        the run only completes when the dispatched call returned a
        stats result (the tool list comes from the same default chat
        path; transport-level tool-list assertions live in
        ``test_default_chat_tools``' pattern)."""
        sink = MemorySink()
        chat = FakeChat([
            _stats_turn("c1"),
            dict(DONE),
        ])
        result = run_loop(GOAL, self.workspace, sink,
                          _settings_for(self, max_steps=2, progress_steps=1),
                          chat=chat)
        self.assertEqual(result.status, "complete")
        stats = _stats_results(sink)[0]
        self.assertEqual(stats["estimate_basis"],
                         "engine_preflight_estimate")
        # The stats call left the conversation a well-formed tool row.
        tool_contents = [m["content"] for m in chat.calls[1]
                         if m.get("role") == "tool"]
        self.assertEqual(len(tool_contents), 1)


class StatsDispatchFigureTests(EngineTestBase):
    """The dispatched result matches a hand-computed expectation from
    the known settings and a scripted usage observation."""

    def test_figures_from_known_settings_and_usage(self):
        # Call 1 observes 200 prompt tokens (the estimate's anchor,
        # under the 468 trigger line so no nudge message is injected);
        # call 2 dispatches the stats call against that state.
        anchor = {"prompt_tokens": 200, "completion_tokens": 7}
        sink = MemorySink()
        chat = FakeChat([
            _read_turn("c1", usage=anchor),
            _stats_turn("c2"),
            dict(DONE),
        ])
        result = run_loop(GOAL, self.workspace, sink,
                          _settings_for(self, max_steps=3, progress_steps=1),
                          chat=chat)
        self.assertEqual(result.status, "complete")
        stats = _stats_results(sink)[0]
        # The estimate is taken at dispatch time and counts the
        # content appended after call 1's observation. The observation
        # marker sits at the list length when the call returned —
        # BEFORE the assistant turn is appended — so the span carries
        # call 1's own assistant turn and tool result, then the stats
        # call's assistant turn (empty content + one tool call: the
        # rough tokens of the function name plus its two-char argument
        # JSON). The stats result row is appended AFTER the estimate
        # runs, so it is not counted. The marker position and the
        # span are derived from the conversation snapshots (the live
        # list mutates afterwards), never hand-indexed.
        marker = len(chat.conversation_snapshots[0])
        span = chat.conversation_snapshots[1][marker:] + [
            {"role": "assistant", "content": None,
             "tool_calls": [
                 tool_call("c2", CONTEXT_WINDOW_STATS_TOOL_NAME, {})]}]
        estimate = 200 + sum(message_tokens(m) for m in span)
        self.assertEqual(stats["window"], WINDOW)
        self.assertEqual(stats["max_tokens"], CAP)
        self.assertEqual(stats["cliff_line"], CLIFF)
        # No growth observed yet (one usable observation); no nudge.
        self.assertIsNone(stats["observed_growth"])
        self.assertIs(stats["nudge_fired"], False)
        # The builder's own composition check: with the engine
        # estimate as the anchor and no delta, every derived figure
        # composes off the exact lines.
        # The builder receives the engine's estimate as its anchor:
        # the last-reported figure and the estimate coincide exactly.
        self.assertEqual(stats["estimated_current_prompt_tokens"], estimate)
        self.assertEqual(stats["last_reported_prompt_tokens"], estimate)
        self.assertEqual(stats["room_to_cliff"], CLIFF - estimate)
        self.assertEqual(stats["room_to_trigger"],
                         WINDOW - CAP - NUDGE_RESERVE_TOKENS - estimate)
        self.assertEqual(stats["usage_percent"],
                         round(estimate / WINDOW * 100, 1))
        line = WINDOW - CAP - NUDGE_RESERVE_TOKENS
        self.assertEqual(stats["trigger_percent"],
                         round(line / WINDOW * 100, 1))

    def test_no_anchor_before_first_observation(self):
        # The first stats call runs with no usage observation yet:
        # the estimate/room fields are None, the exact lines compute.
        sink = MemorySink()
        chat = FakeChat([
            _stats_turn("c1"),
            dict(DONE),
        ])
        result = run_loop(GOAL, self.workspace, sink,
                          _settings_for(self, max_steps=2, progress_steps=1),
                          chat=chat)
        self.assertEqual(result.status, "complete")
        stats = _stats_results(sink)[0]
        self.assertIsNone(stats["estimated_current_prompt_tokens"])
        self.assertIsNone(stats["last_reported_prompt_tokens"])
        self.assertIsNone(stats["room_to_cliff"])
        self.assertIsNone(stats["room_to_trigger"])
        self.assertEqual(stats["cliff_line"], CLIFF)
        self.assertEqual(stats["trigger_line"],
                         trigger_line(WINDOW, CAP, NUDGE_RESERVE_TOKENS))

    def test_growth_and_nudged_flag_pass_through(self):
        # Two usable observations set observed_growth; the band crossing
        # fires the nudge before call 3 — the stats call at call 3 sees
        # the fired flag and the growth figure.
        hot = {"prompt_tokens": 600, "completion_tokens": 5}
        hotter = {"prompt_tokens": 900, "completion_tokens": 5}
        sink = MemorySink()
        chat = FakeChat([
            _read_turn("c1", usage=hot),
            _read_turn("c2", usage=hotter),
            _stats_turn("c3"),
            dict(DONE),
        ])
        result = run_loop(GOAL, self.workspace, sink,
                          _settings_for(self, max_steps=4, progress_steps=1),
                          chat=chat)
        self.assertEqual(result.status, "complete")
        stats = _stats_results(sink)[0]
        # Growth = max(0, 900 - 600) = 300.
        self.assertEqual(stats["observed_growth"], 300)
        self.assertTrue(stats["nudge_fired"])
        # The trigger line carries the growth widening (the same
        # formula the nudge decision measured against).
        self.assertEqual(stats["trigger_line"],
                         trigger_line(WINDOW, CAP, NUDGE_RESERVE_TOKENS,
                                      growth=300))


class StatsNoDisagreementTests(EngineTestBase):
    """The tool's estimate equals the engine's own pre-flight estimate
    for the same state: one estimate, not two.

    The engine's estimate at dispatch time is recomputed independently
    from call 3's conversation snapshot (the pre-flight composition:
    the anchor plus chars-per-token of everything appended after the
    observation moved the anchor), and must equal the tool's figure.
    """

    def test_estimate_equals_the_preflight_composition(self):
        # Call 1 observes 300, call 2 observes 400. The growth band
        # (widened by the observed 100-token growth) puts the trigger
        # line at 368, so the nudge fires before call 3 — the nudge
        # message is inside the estimated span, which makes the
        # snapshot-derived composition below exercise the real path.
        anchor = {"prompt_tokens": 300, "completion_tokens": 5}
        second = {"prompt_tokens": 400, "completion_tokens": 5}
        sink = MemorySink()
        chat = FakeChat([
            _read_turn("c1", usage=anchor),
            _read_turn("c2", usage=second),
            _stats_turn("c3"),
            dict(DONE),
        ])
        result = run_loop(GOAL, self.workspace, sink,
                          _settings_for(self, max_steps=4, progress_steps=1),
                          chat=chat)
        self.assertEqual(result.status, "complete")
        tool_figure = _stats_results(sink)[0][
            "estimated_current_prompt_tokens"]
        # The tool's figure must equal the pre-flight estimate the
        # engine computes for the same state, recomputed here from
        # the conversation: the anchor (400, observed at call 2) plus
        # the rough tokens of the content appended after that
        # observation. The observation marker sits at the list length
        # when call 2 returned — before its assistant turn is appended
        # — so the counted span starts at call 2's assistant message
        # and runs through everything appended after it (call 2's tool
        # result, any injected nudge message, and the stats call's own
        # assistant turn); the stats result row is appended after the
        # estimate runs, so the span ends before it. The marker and
        # the span are derived from the conversation snapshots (the
        # live list mutates afterwards), never hand-indexed.
        marker = len(chat.conversation_snapshots[1])
        dispatch_snapshot = chat.conversation_snapshots[2]
        span = dispatch_snapshot[marker:]
        engine_figure = 400 + sum(message_tokens(m) for m in span)
        # The stats call's assistant turn was appended after call 3's
        # request snapshot — the engine's dispatch-time estimate
        # counts it too.
        stats_turn_message = _stats_turn("c3")
        engine_figure += message_tokens(stats_turn_message)
        self.assertIsNotNone(tool_figure)
        self.assertEqual(tool_figure, engine_figure)


class StatsDuplicateLadderTests(EngineTestBase):
    """A repeated identical stats call is legitimate: the duplicate
    ladder must not block or stop it."""

    def test_repeated_stats_calls_are_never_blocked(self):
        sink = MemorySink()
        chat = FakeChat([
            _stats_turn("c1"),
            _stats_turn("c2"),
            _stats_turn("c3"),
            dict(DONE),
        ])
        result = run_loop(GOAL, self.workspace, sink,
                          _settings_for(self, max_steps=4, progress_steps=1),
                          chat=chat)
        self.assertEqual(result.status, "complete")
        self.assertEqual(len(_stats_results(sink)), 3)
        self.assertEqual([e for e in sink.events
                          if e["kind"] in ("duplicate_blocked", "stuck",
                                           "duplicate_warning")], [])


if __name__ == "__main__":
    unittest.main()
