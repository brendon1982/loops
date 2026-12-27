"""Tests for :mod:`shared.context_pressure`: budget, reserve, nudge.

Covers the prompt-token parsing edge cases (missing usage, malformed
counts), the effective band-percentage reserve, the derived budget
trigger (including the pin that it fires where the old 80%-of-window
trigger would not, and vice versa), and the nudge-once state machine.
The growth-aware band tests live in ``test_context_pressure_band``;
the shared budget/incident fixtures live in
``context_pressure_helpers``.
"""

import sys
import unittest
from pathlib import Path

# Allow running this module directly (`python shared/tests/context/test_context_pressure.py`)
# as well as via discovery from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from shared.tests.context.context_pressure_helpers import (
    CAP,
    INCIDENT_CAP,
    INCIDENT_LINE,
    INCIDENT_WINDOW,
    NUDGE_RESERVE_BAND_PERCENT,
    NUDGE_RESERVE_TOKENS,
    TRIGGER_LINE,
    WINDOW,
    setUpModule,  # noqa: F401 (per-module network guard)
    tearDownModule,  # noqa: F401
)
from shared.context_pressure import (
    COMPACT_NUDGE_TEXT,
    NudgeDecision,
    budget_threshold,
    effective_reserve,
    nudge_text,
    prompt_tokens,
    trigger_line,
)


class PromptTokensTests(unittest.TestCase):
    def test_basic_parse(self):
        usage = {"prompt_tokens": 8000, "completion_tokens": 100}
        self.assertEqual(prompt_tokens(usage), 8000)

    def test_missing_usage_returns_none(self):
        self.assertIsNone(prompt_tokens(None))
        self.assertIsNone(prompt_tokens({}))

    def test_non_numeric_prompt_returns_none(self):
        self.assertIsNone(prompt_tokens({"prompt_tokens": "abc"}))
        self.assertIsNone(prompt_tokens({"prompt_tokens": None}))

    def test_non_dict_usage_returns_none(self):
        self.assertIsNone(prompt_tokens(42))
        self.assertIsNone(prompt_tokens("usage"))

    def test_zero_prompt_tokens_is_zero_not_none(self):
        # A genuine zero-prompt call is not garbage; it is 0.
        self.assertEqual(prompt_tokens({"prompt_tokens": 0}), 0)


class BudgetThresholdTests(unittest.TestCase):
    def test_due_above_the_trigger_line(self):
        # One token over the line: the budget is breached.
        self.assertTrue(budget_threshold(TRIGGER_LINE + 1, WINDOW, CAP))

    def test_not_due_at_the_trigger_line(self):
        # Exactly at the line is NOT a breach ("exceeds", not "reaches").
        self.assertFalse(budget_threshold(TRIGGER_LINE, WINDOW, CAP))

    def test_below_line_not_due(self):
        self.assertFalse(budget_threshold(50000, WINDOW, CAP))

    def test_none_tokens_never_due(self):
        self.assertFalse(budget_threshold(None, WINDOW, CAP))

    def test_larger_cap_moves_the_line_earlier(self):
        # A 64k response cap out of the 128k window puts the line at
        # 63k minus the reserve: the same prompt is fine with a small
        # cap and breaches with a large one.
        self.assertFalse(budget_threshold(60000, WINDOW, 64000))
        self.assertTrue(budget_threshold(63500, WINDOW, 64000))

    def test_reserve_shifts_the_line_earlier(self):
        line_zero = WINDOW - CAP
        self.assertFalse(budget_threshold(line_zero, WINDOW, CAP, reserve=0))
        self.assertTrue(budget_threshold(line_zero, WINDOW, CAP,
                                         reserve=NUDGE_RESERVE_TOKENS))

    def test_larger_cap_moves_the_line_earlier_with_the_derived_reserve(self):
        # The derived reserve scales with the band: cap 64000 leaves a
        # 64000 band -> 1920 tokens of reserve, line 62080. The same
        # 63500 prompt that breached under the 16k cap breaches here.
        self.assertEqual(effective_reserve(WINDOW, 64000), 1920)
        self.assertTrue(budget_threshold(63500, WINDOW, 64000))
        self.assertFalse(budget_threshold(62080, WINDOW, 64000))


class EffectiveReserveTests(unittest.TestCase):
    def test_percent_of_the_band(self):
        # 3% of the 111616 band, over the floor.
        self.assertEqual(effective_reserve(WINDOW, CAP), 3348)
        self.assertEqual(NUDGE_RESERVE_BAND_PERCENT, 0.03)

    def test_floor_on_tiny_bands(self):
        # band 21000 (22000 - 1000) -> 3% = 630, over the floor.
        self.assertEqual(effective_reserve(22000, 1000), 630)
        # band 17000 -> 3% = 510, just under the floor -> 512.
        self.assertEqual(effective_reserve(18000, 1000),
                         NUDGE_RESERVE_TOKENS)
        # band 10000 -> 3% = 300, under the floor -> 512.
        self.assertEqual(effective_reserve(11000, 1000),
                         NUDGE_RESERVE_TOKENS)
        # Zero band: the floor is all there is.
        self.assertEqual(effective_reserve(1000, 1000),
                         NUDGE_RESERVE_TOKENS)

    def test_explicit_reserve_overrides(self):
        self.assertEqual(effective_reserve(WINDOW, CAP, reserve=0), 0)
        self.assertEqual(effective_reserve(WINDOW, CAP, reserve=999), 999)
        self.assertIsNone(effective_reserve(WINDOW, CAP, reserve=-1))
        self.assertIsNone(effective_reserve(WINDOW, CAP, reserve="junk"))

    def test_incident_config_sits_well_below_the_cliff(self):
        # The incident config (window 131072, cap 16384): the derived
        # reserve is 3440 and the fixed trigger line sits at least
        # ~3k tokens below the cliff — the old fixed-512 line left
        # only 512, which the nudge text alone consumed.
        self.assertEqual(effective_reserve(INCIDENT_WINDOW, INCIDENT_CAP),
                         3440)
        line = trigger_line(INCIDENT_WINDOW, INCIDENT_CAP)
        cliff = INCIDENT_WINDOW - INCIDENT_CAP
        self.assertEqual(line, INCIDENT_LINE)
        self.assertGreaterEqual(cliff - line, 3000)

    def test_malformed_inputs_return_none(self):
        self.assertIsNone(effective_reserve(None, CAP))
        self.assertIsNone(effective_reserve("big", CAP))
        self.assertIsNone(effective_reserve(WINDOW, None))
        self.assertIsNone(effective_reserve(WINDOW, -100))
        self.assertIsNone(effective_reserve(0, CAP))

    def test_malformed_inputs_never_nudge(self):
        self.assertFalse(budget_threshold(5000, None, CAP))
        self.assertFalse(budget_threshold(5000, "big", CAP))
        self.assertFalse(budget_threshold(5000, WINDOW, None))
        self.assertFalse(budget_threshold(5000, 0, CAP))
        self.assertFalse(budget_threshold(5000, -100, CAP))

    def test_numeric_string_inputs_are_accepted(self):
        # The counts come from the model; the window/cap from settings
        # a caller may have built by hand as strings.
        self.assertTrue(budget_threshold(120000, str(WINDOW), str(CAP)))

    def test_budget_fires_where_the_old_percent_trigger_would_not(self):
        # The pin for the semantics change: window 10,000 with a 3,000
        # response cap puts the cliff (prompt + cap > window) at 7,000
        # tokens. A prompt of 6,800 (68% of the window) is below any
        # 80%-of-window trigger but only 200 tokens short of the cliff:
        # the budget trigger must fire where the percent trigger stays
        # quiet.
        prompt = 6800
        self.assertLess(prompt / 10000, 0.8)  # the percent trigger stays quiet
        self.assertEqual(10000 - 3000 - prompt, 200)  # the cliff is near
        self.assertTrue(budget_threshold(prompt, 10000, 3000))

    def test_budget_stays_quiet_where_the_old_percent_trigger_would_fire(self):
        # The reverse pin: window 128,000, small response cap 1,000 ->
        # the cliff sits at ~127,000. A prompt at 80% of the window
        # (102,400) crosses every percent-of-window threshold but leaves
        # ~24k tokens of runway: the budget trigger must NOT fire.
        self.assertTrue(102400 / 128000 >= 0.8)  # the old trigger fires here
        self.assertFalse(budget_threshold(102400, 128000, 1000))


class NudgeTextTests(unittest.TestCase):
    def test_room_is_interpolated(self):
        text = nudge_text(8700)
        self.assertIn("8700", text)
        self.assertEqual(text, COMPACT_NUDGE_TEXT.format(room=8700))


class NudgeDecisionTests(unittest.TestCase):
    def _messages_with_tool(self):
        return [
            {"role": "user", "content": "go"},
            {"role": "assistant", "content": None, "tool_calls": [
                {"id": "call_1", "type": "function",
                 "function": {"name": "run_command", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "call_1", "content": "ok"},
        ]

    def _should(self, decision):
        return decision.should_nudge(self._messages_with_tool(),
                                     context_window=WINDOW, max_tokens=CAP)

    def test_no_nudge_without_usage(self):
        decision = NudgeDecision()
        self.assertFalse(self._should(decision))

    def test_no_nudge_below_budget_line(self):
        decision = NudgeDecision()
        decision.observe({"prompt_tokens": 50000})  # well below the line
        self.assertFalse(self._should(decision))

    def test_nudge_above_budget_line(self):
        decision = NudgeDecision()
        decision.observe({"prompt_tokens": WINDOW})  # over the line
        self.assertTrue(self._should(decision))

    def test_bigger_response_cap_earns_the_nudge_earlier(self):
        # 64,000 of 128,000: quiet against a 16k cap (the line is
        # ~108k), due against a 64k cap (the line is ~62k).
        small_cap = NudgeDecision()
        small_cap.observe({"prompt_tokens": 64000})
        self.assertFalse(small_cap.should_nudge(self._messages_with_tool(),
                                                context_window=WINDOW,
                                                max_tokens=CAP))
        big_cap = NudgeDecision()
        big_cap.observe({"prompt_tokens": 64000})
        self.assertTrue(big_cap.should_nudge(self._messages_with_tool(),
                                             context_window=WINDOW,
                                             max_tokens=64000))

    def test_nudge_at_most_once(self):
        decision = NudgeDecision()
        decision.observe({"prompt_tokens": 127000})  # well over the line
        messages = self._messages_with_tool()
        self.assertTrue(decision.should_nudge(messages, context_window=WINDOW,
                                              max_tokens=CAP))
        # Even with even higher pressure the second check stays quiet.
        decision.observe({"prompt_tokens": 127500})
        self.assertFalse(decision.should_nudge(messages, context_window=WINDOW,
                                               max_tokens=CAP))

    def test_no_nudge_when_nothing_compactable(self):
        decision = NudgeDecision()
        decision.observe({"prompt_tokens": 127000})
        # No tool results at all: suppressed, and the guard is NOT
        # consumed -- a later check with tool results still fires.
        self.assertFalse(decision.should_nudge(
            [{"role": "user", "content": "hi"}], context_window=WINDOW,
            max_tokens=CAP))
        self.assertTrue(self._should(decision))

    def test_observe_skips_unusable_usage(self):
        decision = NudgeDecision()
        decision.observe(None)
        self.assertIsNone(decision.last_prompt_tokens)
        decision.observe({"prompt_tokens": 127000})
        self.assertEqual(decision.last_prompt_tokens, 127000)
        # A malformed follow-up does not zero the last known count.
        decision.observe({"prompt_tokens": "x"})
        self.assertEqual(decision.last_prompt_tokens, 127000)

    def test_room_left_reports_the_budget_gap(self):
        decision = NudgeDecision()
        self.assertIsNone(decision.room_left(WINDOW, CAP))
        decision.observe({"prompt_tokens": 100000})
        # 128000 - 16384 - 3348 (3% of the band) - 100000 = 8268.
        self.assertEqual(decision.room_left(WINDOW, CAP), 8268)

    def test_room_left_never_negative(self):
        decision = NudgeDecision()
        decision.observe({"prompt_tokens": 130000})  # already over the cliff
        self.assertEqual(decision.room_left(WINDOW, CAP), 0)

    def test_fresh_instance_resets_guard(self):
        # Each run gets a fresh decision: the once-guard is per run.
        first = NudgeDecision()
        first.observe({"prompt_tokens": 127000})
        self.assertTrue(self._should(first))
        second = NudgeDecision()
        second.observe({"prompt_tokens": 127000})
        self.assertTrue(self._should(second))


if __name__ == "__main__":
    unittest.main()
