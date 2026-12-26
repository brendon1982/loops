#!/usr/bin/env python3
"""The chat engine's ``context_window_stats`` tool wiring.

The turn offers the shared spec (``shared.context_stats``) on top of
the registry list and dispatches a call against the turn's live
context state: the settings window and the turn's ``max_tokens``
cap, the turn's :class:`shared.context_pressure.NudgeDecision`
(last report, observed growth, nudged flag), and the SAME pre-flight
estimate :mod:`chat_engine.overflow_guard` computes — so the
reported figure can never disagree with the guard's refusal decision
(the no-disagreement property pinned below). The duplicate ladder
never fires on the tool: an identical repeated stats call is
legitimate.

Run with:  python -m unittest ralphman.tests.test_chat_engine_context_stats -v
"""

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Per-module guards (network + chat-store flush), installed below.
from shared import chat_store_guard, network_guard  # noqa: E402


def setUpModule():
    """Install both per-module guards (network + chat-store flush)."""
    network_guard.setUpModule()
    chat_store_guard.setUpModule()


def tearDownModule():
    """Uninstall both per-module guards; the store guard reports leaks."""
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()


from chat_engine_helpers import (  # noqa: E402
    ChatEngineTestCase,
    fake_chat_fn,
)
from shared.context_pressure import (  # noqa: E402
    NUDGE_RESERVE_BAND_PERCENT,
    NUDGE_RESERVE_TOKENS,
    message_tokens,
    trigger_line,
)
from shared.context_stats import (  # noqa: E402
    CONTEXT_WINDOW_STATS_TOOL_NAME,
)

#: The turn's response cap (the same pair the nudge check and the
#: pre-flight guard receive): window 128000, cap 16384 — the cliff
#: is 111616 and the trigger line is 111616 minus the derived
#: nudge-band reserve (3% of the band, over the 512 floor).
CAP = 16384
WINDOW = 128000
CLIFF = WINDOW - CAP
LINE = (WINDOW - CAP
        - max(NUDGE_RESERVE_TOKENS,
              int((WINDOW - CAP) * NUDGE_RESERVE_BAND_PERCENT)))


def _usage(prompt_tokens, completion_tokens=10):
    return {"prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens}


def _read_call(call_id):
    return {"content": "", "tool_calls": [{
        "id": call_id, "type": "function",
        "function": {"name": "read_file",
                     "arguments": '{"path": "missing.txt"}'}}]}


def _stats_call(call_id):
    return {"content": "", "tool_calls": [{
        "id": call_id, "type": "function",
        "function": {"name": CONTEXT_WINDOW_STATS_TOOL_NAME,
                     "arguments": "{}"}}]}


def _stats_results(store, chat_id):
    """Every parsed ``context_window_stats`` tool result, in order."""
    results = []
    for message in store.list_messages(chat_id):
        if message.get("role") != "tool":
            continue
        content = message.get("content") or ""
        try:
            parsed = json.loads(content)
        except json.JSONDecodeError:
            continue
        if parsed.get("estimate_basis") == "chat_preflight_estimate":
            results.append(parsed)
    return results


class StatsToolOfferedTest(ChatEngineTestCase):
    """The sent tool list carries the stats spec (transport level)."""

    def test_api_call_offers_context_window_stats(self):
        seen = []

        def chat_fn(base_url, api_key, model, messages, **kwargs):
            seen.append([spec.get("function", {}).get("name")
                         for spec in kwargs.get("tools") or []])
            return {"content": "ok"}

        self._turn(chat_fn, max_tokens=CAP)
        self.assertTrue(seen)
        for names in seen:
            self.assertIn(CONTEXT_WINDOW_STATS_TOOL_NAME, names)


class StatsDispatchFigureTest(ChatEngineTestCase):
    """The dispatched result matches a hand-computed expectation from
    the known budget and a scripted usage observation."""

    def _stats_turn(self, anchor, cap=CAP, second_usage=None):
        """One turn: a read call observes ``anchor`` (and optionally a
        second read call observes ``second_usage``), then the stats
        call runs; returns the parsed stats result plus the turn's
        captured views."""
        responses = [
            dict(_read_call("call1"), usage=anchor),
            _stats_call("call2"),
            {"content": "done"},
        ]
        if second_usage:
            responses = [
                dict(_read_call("call1"), usage=anchor),
                dict(_read_call("call2"), usage=second_usage),
                _stats_call("call3"),
                {"content": "done"},
            ]
        chat_fn, calls = fake_chat_fn(responses)
        self._turn(chat_fn, text="stats turn", max_tokens=cap)
        results = _stats_results(self.store, self.chat["id"])
        self.assertEqual(len(results), 1)
        return results[0], calls

    def test_figures_from_known_budget_and_usage(self):
        anchor = _usage(20000)
        stats, _ = self._stats_turn(anchor)
        self.assertEqual(stats["window"], WINDOW)
        self.assertEqual(stats["max_tokens"], CAP)
        self.assertEqual(stats["cliff_line"], CLIFF)
        # No growth observed yet (one usable observation); no nudge.
        self.assertIsNone(stats["observed_growth"])
        self.assertFalse(stats["nudge_fired"])
        # The estimate: the anchor plus the content appended after
        # the observation moved it. The observation marker sits at
        # the view length when call 1 returned — BEFORE the read's
        # assistant turn is appended — so the span carries the read
        # turn, its tool result, the stats call's assistant turn, and
        # any injected nudge (none here: 20000 is far under the line).
        # Recomputed independently with the shared counter the guard uses.
        estimate = stats["estimated_current_prompt_tokens"]
        self.assertIsNotNone(estimate)
        self.assertGreaterEqual(estimate, 20000)
        self.assertEqual(stats["room_to_cliff"], CLIFF - estimate)
        self.assertEqual(stats["room_to_trigger"], LINE - estimate)
        self.assertEqual(stats["usage_percent"],
                         round(estimate / WINDOW * 100, 1))
        self.assertEqual(stats["trigger_line"], LINE)
        self.assertEqual(stats["trigger_percent"],
                         round(LINE / WINDOW * 100, 1))

    def test_growth_and_nudged_flag_pass_through(self):
        # Two usable observations set observed_growth; the widened
        # band crossing fires the nudge — the stats call sees the
        # fired flag and the growth figure. Both observations stay
        # under the cliff (111616) and under the guard's estimate of
        # the next request, so the turn is never refused.
        hot = _usage(110000)
        hotter = _usage(110800)
        stats, _ = self._stats_turn(hot, second_usage=hotter)
        # Growth = max(0, 110800 - 110000) = 800.
        self.assertEqual(stats["observed_growth"], 800)
        self.assertTrue(stats["nudge_fired"])
        # The trigger line carries the growth widening (the same
        # formula the nudge decision measured against).
        self.assertEqual(stats["trigger_line"],
                         trigger_line(WINDOW, CAP, growth=800))

    def test_no_anchor_before_first_observation(self):
        # The first model call carries no usage: the estimate/room
        # fields are None, the exact lines still compute.
        responses = [_stats_call("call1"), {"content": "done"}]
        chat_fn, _ = fake_chat_fn(responses)
        self._turn(chat_fn, text="stats turn", max_tokens=CAP)
        stats = _stats_results(self.store, self.chat["id"])[0]
        self.assertIsNone(stats["estimated_current_prompt_tokens"])
        self.assertIsNone(stats["last_reported_prompt_tokens"])
        self.assertIsNone(stats["room_to_cliff"])
        self.assertIsNone(stats["room_to_trigger"])
        self.assertEqual(stats["cliff_line"], CLIFF)
        self.assertEqual(stats["trigger_line"], LINE)


class StatsNoDisagreementTest(ChatEngineTestCase):
    """The tool's estimate equals the pre-flight estimate for the
    same state: one estimate, not two.

    Recomputed independently from the request view the stats call's
    own model call carries: the anchor plus the rough tokens of the
    content appended after the observation moved it (the guard's
    marker-plus-anchor composition).
    """

    def test_estimate_equals_the_preflight_composition(self):
        # Call 1 (a read) observes 20000; call 2 dispatches the stats
        # call. No nudge fires (20000 is far under the line), so the
        # span between the marker and the stats request is exactly
        # the read turn + tool result + the stats call's own turn.
        anchor = _usage(20000)
        responses = [
            dict(_read_call("call1"), usage=anchor),
            _stats_call("call2"),
            {"content": "done"},
        ]
        chat_fn, calls = fake_chat_fn(responses)
        self._turn(chat_fn, text="stats turn", max_tokens=CAP)
        stats = _stats_results(self.store, self.chat["id"])[0]
        tool_figure = stats["estimated_current_prompt_tokens"]
        # Call 2's request view: the guard's estimate at dispatch
        # time is the anchor (20000, observed when call 1 returned —
        # the marker sits at the view length THEN, before call 1's
        # assistant turn and tool result are appended) plus the rough
        # tokens of everything appended after the marker: the read
        # turn and its tool result. The stats call's own assistant
        # turn is appended AFTER call 2's request snapshot — but
        # BEFORE the batch dispatches — so the dispatch-time estimate
        # counts it too. The stats result row is appended after the
        # estimate runs, so it is not counted. The marker position
        # is derived from the fake's own snapshots (the live list
        # mutates afterwards), never hand-indexed.
        marker = len(calls["all_messages"][0])
        span = calls["all_messages"][1][marker:]
        engine_figure = 20000 + sum(message_tokens(m) for m in span)
        engine_figure += message_tokens(_stats_call("call2"))
        self.assertIsNotNone(tool_figure)
        self.assertEqual(tool_figure, engine_figure)


class StatsDuplicateLadderTest(ChatEngineTestCase):
    """A repeated identical stats call is legitimate: the duplicate
    ladder must not block or stop it."""

    def test_repeated_stats_calls_are_never_blocked(self):
        responses = [
            _stats_call("call1"),
            _stats_call("call2"),
            _stats_call("call3"),
            {"content": "done"},
        ]
        chat_fn, _ = fake_chat_fn(responses)
        result = self._turn(chat_fn, text="stats turn", max_tokens=CAP)
        self.assertEqual(result["reply"], "done")
        self.assertEqual(
            len(_stats_results(self.store, self.chat["id"])), 3)


if __name__ == "__main__":
    unittest.main()
