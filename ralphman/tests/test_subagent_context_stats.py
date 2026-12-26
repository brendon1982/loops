#!/usr/bin/env python3
"""The subagent runner's ``context_window_stats`` tool wiring.

The runner offers the shared spec (``shared.context_stats``) on top of
the registry list and dispatches a call against the run's live state:
the settings trio, the run's :class:`NudgeDecision`, and the SAME
pre-flight estimate :func:`shared.context_overflow.estimate` computes —
so the reported figure can never disagree with the runner's refusal
decision (the no-disagreement property pinned below). The duplicate
ladder never fires on the tool: it is read-only with no side effects.

Run with:  python -m unittest ralphman.tests.test_subagent_context_stats -v
"""

import json
import os
import sys
import unittest
from unittest import mock

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, ".."))
sys.path.insert(0, os.path.join(_HERE, "..", "migrations"))
sys.path.insert(0, _HERE)

from shared import network_guard  # noqa: E402


def setUpModule():
    """Install the fail-fast network guard (AGENTS.md requirement)."""
    network_guard.setUpModule()


def tearDownModule():
    """Restore the real ``socket.create_connection``."""
    network_guard.tearDownModule()


from shared.context_pressure import (  # noqa: E402
    NUDGE_RESERVE_TOKENS,
    message_tokens,
    trigger_line,
)
from shared.context_stats import (  # noqa: E402
    CONTEXT_WINDOW_STATS_TOOL_NAME,
)

from ralphman.subagent.runner import _make_default_chat, STATUS_COMPLETE  # noqa: E402
from ralphman.subagent.settings import SubagentSettings  # noqa: E402

_LOOP_TESTS = os.path.join(_HERE, "..", "loop", "tests")
if _LOOP_TESTS not in sys.path:
    sys.path.insert(0, _LOOP_TESTS)
from fakes import FakeChat, tool_call  # noqa: E402

from subagent_runner_helpers import (  # noqa: E402
    REPORT_ARGS,
    SubagentRunnerTemplateMixin,
)

#: The settings the stats tests drive: window 1,000 - cap 20 gives the
#: cliff at 980; the fixed-reserve trigger line is 468. The anchor
#: usages stay under that line so no nudge fires and the figures stay
#: hand-computable.
WINDOW = 1000
CAP = 20
CLIFF = WINDOW - CAP
LINE = WINDOW - CAP - NUDGE_RESERVE_TOKENS

STATS_SETTINGS = SubagentSettings(context_window=WINDOW, max_tokens=CAP)

DONE = {"content": "Done.", "tool_calls": [
    tool_call("c9", "subagent_report", REPORT_ARGS)]}


def _usage(prompt_tokens):
    return {"prompt_tokens": prompt_tokens, "completion_tokens": 5}


def _read_turn(call_id, usage=None):
    turn = {"content": "", "tool_calls": [
        tool_call(call_id, "read_file", {"path": "marker.txt"})]}
    if usage is not None:
        turn["usage"] = usage
    return turn


def _stats_turn(call_id, usage=None):
    turn = {"content": "", "tool_calls": [
        tool_call(call_id, CONTEXT_WINDOW_STATS_TOOL_NAME, {})]}
    if usage is not None:
        turn["usage"] = usage
    return turn


def _stats_result(store, run_id):
    """The parsed ``context_window_stats`` tool result of one run."""
    rows = store.list_subagent_messages(run_id)
    for row in rows:
        if row.get("role") != "tool":
            continue
        content = row.get("content") or ""
        if not content.startswith("{"):
            continue
        try:
            parsed = json.loads(content)
        except json.JSONDecodeError:
            continue
        if parsed.get("estimate_basis") == "runner_preflight_estimate":
            return parsed
    raise AssertionError("no context_window_stats result in the transcript")


class SubagentStatsOfferedTest(unittest.TestCase):
    """The offered tool list carries the stats spec (transport level)."""

    def test_default_chat_offers_the_stats_spec(self):
        captured = {}

        def fake_api_chat(base_url, api_key, model, messages, **kwargs):
            captured["tools"] = kwargs.get("tools") or []
            return {"content": "done"}

        with mock.patch("shared.api_router.chat", fake_api_chat):
            _make_default_chat(SubagentSettings())(
                [{"role": "user", "content": "hi"}])
        names = [spec.get("function", {}).get("name")
                 for spec in captured["tools"]]
        self.assertIn(CONTEXT_WINDOW_STATS_TOOL_NAME, names)
        # The spec is offered exactly once (a plain append, never a
        # registry replacement).
        self.assertEqual(names.count(CONTEXT_WINDOW_STATS_TOOL_NAME), 1)


class SubagentStatsDispatchTest(SubagentRunnerTemplateMixin,
                                unittest.TestCase):
    """The dispatched result matches a hand-computed expectation from
    the known settings and a scripted usage observation."""

    def test_figures_from_known_settings_and_usage(self):
        # Call 1 observes 400 prompt tokens; call 2 dispatches the
        # stats call (also carrying usable usage, 420). At dispatch the
        # estimate marker sits at the current view length, so the
        # estimate is the anchor exactly: 420.
        run = self.new_run()
        chat = FakeChat([
            _read_turn("c1", usage=_usage(400)),
            _stats_turn("c2", usage=_usage(420)),
            dict(DONE),
        ])
        result = self.run_it(run["id"], chat, settings=STATS_SETTINGS)
        self.assertEqual(result.status, STATUS_COMPLETE)
        stats = _stats_result(self.store, run["id"])
        self.assertEqual(stats["window"], WINDOW)
        self.assertEqual(stats["max_tokens"], CAP)
        self.assertEqual(stats["last_reported_prompt_tokens"], 420)
        self.assertEqual(stats["estimated_current_prompt_tokens"], 420)
        # Growth = 420 - 400 = 20 (the second usable observation).
        self.assertEqual(stats["observed_growth"], 20)
        # The trigger line carries the growth widening (the same
        # formula the nudge decision measured against).
        self.assertEqual(stats["trigger_line"],
                         trigger_line(WINDOW, CAP, NUDGE_RESERVE_TOKENS,
                                      growth=20))
        self.assertEqual(stats["cliff_line"], CLIFF)
        self.assertEqual(stats["room_to_cliff"], CLIFF - 420)
        self.assertEqual(stats["room_to_trigger"],
                         LINE - 20 - 420)
        self.assertEqual(stats["usage_percent"], round(420 / WINDOW * 100, 1))
        self.assertEqual(stats["trigger_percent"],
                         round((LINE - 20) / WINDOW * 100, 1))
        # No nudge fired (400 and 420 are both under their lines).
        self.assertIs(stats["nudge_fired"], False)
        self.assertEqual(stats["estimate_basis"],
                         "runner_preflight_estimate")

    def test_no_anchor_before_first_observation(self):
        # The stats call runs with no usage observation yet: the
        # estimate/room fields are None, the exact lines compute.
        run = self.new_run()
        chat = FakeChat([
            _stats_turn("c1"),
            dict(DONE),
        ])
        result = self.run_it(run["id"], chat, settings=STATS_SETTINGS)
        self.assertEqual(result.status, STATUS_COMPLETE)
        stats = _stats_result(self.store, run["id"])
        self.assertIsNone(stats["last_reported_prompt_tokens"])
        self.assertIsNone(stats["estimated_current_prompt_tokens"])
        self.assertIsNone(stats["room_to_cliff"])
        self.assertIsNone(stats["room_to_trigger"])
        self.assertEqual(stats["cliff_line"], CLIFF)
        self.assertEqual(stats["trigger_line"],
                         trigger_line(WINDOW, CAP, NUDGE_RESERVE_TOKENS))

    def test_growth_and_nudged_flag_pass_through(self):
        # Two usable observations set observed_growth; the growth
        # widens the trigger band so the nudge fires before call 3 —
        # the stats call at call 3 sees the fired flag and the growth.
        run = self.new_run()
        chat = FakeChat([
            _read_turn("c1", usage=_usage(400)),
            _read_turn("c2", usage=_usage(700)),
            _stats_turn("c3"),
            dict(DONE),
        ])
        result = self.run_it(run["id"], chat, settings=STATS_SETTINGS)
        self.assertEqual(result.status, STATUS_COMPLETE)
        stats = _stats_result(self.store, run["id"])
        # Growth = 700 - 400 = 300.
        self.assertEqual(stats["observed_growth"], 300)
        self.assertTrue(stats["nudge_fired"])
        self.assertEqual(stats["trigger_line"],
                         trigger_line(WINDOW, CAP, NUDGE_RESERVE_TOKENS,
                                      growth=300))


class SubagentStatsNoDisagreementTest(SubagentRunnerTemplateMixin,
                                      unittest.TestCase):
    """The tool's estimate equals the runner's own pre-flight estimate
    for the same state: one estimate, not two."""

    def test_estimate_equals_the_preflight_estimate(self):
        # Call 1 observes 400 (the estimate marker moves to the view
        # length then — the system message plus the two seeded task
        # turns). Call 2 dispatches the stats call WITHOUT usage, so
        # the marker does not move: the dispatch-time estimate is the
        # anchor plus the rough tokens of everything appended after
        # the observation (call 1's assistant turn and its tool
        # result).
        run = self.new_run()
        chat = FakeChat([
            _read_turn("c1", usage=_usage(400)),
            _stats_turn("c2"),
            dict(DONE),
        ])
        # Capture the transcript as it stood when call 2 dispatched
        # (the stats call): at that instant the persisted rows are
        # the two seeded task turns plus call 1's assistant turn and
        # its tool result — the span the estimate counts. The wrapper
        # fires once per model call; the stats dispatch is call 2.
        rows_at_dispatch = []
        seen_calls = []

        def capture_chat(messages):
            reply = chat(messages)
            seen_calls.append(list(messages))
            if len(seen_calls) == 2:
                rows_at_dispatch.extend(
                    self.store.list_subagent_messages(run["id"]))
            return reply

        result = self.run_it(run["id"], capture_chat,
                             settings=STATS_SETTINGS)
        self.assertEqual(result.status, STATUS_COMPLETE)
        stats = _stats_result(self.store, run["id"])
        # The runner's pre-flight composition, recomputed here from
        # the transcript captured at dispatch: the anchor (400) plus
        # the rough tokens of the messages appended after the
        # observation. The marker sat at the view length at call 1 —
        # the system message plus the two seeded task turns — so the
        # counted span starts at the first transcript row after them:
        # call 1's assistant turn and its tool result (the two rows
        # past the seeded pair).
        seeded = 2  # the two task turns seeded before call 1
        appended = sum(message_tokens(row)
                       for row in rows_at_dispatch[seeded:])
        self.assertEqual(stats["estimated_current_prompt_tokens"],
                         400 + appended)


if __name__ == "__main__":
    unittest.main()
