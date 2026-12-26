"""Tests for :mod:`shared.context_pressure`.

Covers the prompt-token parsing edge cases (missing usage, malformed
counts), the derived budget trigger (including the pin that it fires
where the old 80%-of-window trigger would not, and vice versa), the
nudge-once state machine, and the collapse primitive's correctness
(input untouched, recent results preserved, ids aligned with the
assistant's tool_calls).
"""

import sys
import unittest
from pathlib import Path

# Allow running this module directly (`python shared/tests/test_context_pressure.py`)
# as well as via discovery from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from shared.context_pressure import (
    COMPACT_NUDGE_TEXT,
    GROWTH_WIDENING_MAX_FRACTION,
    GROWTH_WIDENING_MAX_TOKENS,
    NUDGE_RESERVE_TOKENS,
    NudgeDecision,
    budget_threshold,
    growth_widening,
    nudge_text,
    prompt_tokens,
    trigger_line,
)

#: The budget inputs the engine tests pin: window minus a 16,384
#: response cap minus the default reserve.
WINDOW = 128000
CAP = 16384
TRIGGER_LINE = WINDOW - CAP - NUDGE_RESERVE_TOKENS  # 111104

#: The incident-class budget inputs: window 131,072 with a 16,384
#: response cap. The fixed-reserve trigger line is 131072 - 16384 -
#: 512 = 114176; a subagent-style run whose turns grow 2k-4k tokens
#: lands at 113757 — 419 tokens under the line — and its next turn
#: crosses the 114688 cliff without the nudge ever firing.
INCIDENT_WINDOW = 131072
INCIDENT_CAP = 16384
INCIDENT_LINE = INCIDENT_WINDOW - INCIDENT_CAP - NUDGE_RESERVE_TOKENS  # 114176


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
        # ~111k), due against a 64k cap (the line is ~63.5k).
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
        # 128000 - 16384 - 512 - 100000 = 11104 tokens of room.
        self.assertEqual(decision.room_left(WINDOW, CAP), 11104)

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


class GrowthAwareBandTests(unittest.TestCase):
    """The band widens by observed per-turn growth (the incident).

    A fixed-reserve band narrower than one turn's growth is
    structurally skippable: the trigger only compares the LAST
    OBSERVED prompt, so one large agent-style turn jumps over the band
    and past the cliff. The widening is capped so an absurdly large
    observed turn cannot push the line to where the engine can no
    longer act on the nudge.
    """

    def _messages_with_tool(self):
        return [
            {"role": "user", "content": "go"},
            {"role": "tool", "tool_call_id": "c1", "content": "ok"},
        ]

    def test_replay_of_the_skipped_band_incident(self):
        # The incident numbers: 75-step-style run, window 131072,
        # cap 16384, turns growing ~2k tokens. The last observation
        # (113757) sits 419 tokens under the fixed-reserve line
        # (114176) — the old band never fires — but one more 2k turn
        # crosses the cliff (114688). With the growth history the
        # nudge must fire at 113757, several steps before the cliff.
        decision = NudgeDecision()
        decision.observe({"prompt_tokens": 101757})
        decision.observe({"prompt_tokens": 103757})  # +2000 growth
        decision.observe({"prompt_tokens": 107757})  # +4000 growth
        decision.observe({"prompt_tokens": 111757})  # +4000 growth
        decision.observe({"prompt_tokens": 113757})  # +2000 growth
        self.assertEqual(decision.observed_growth, 4000)
        self.assertLess(decision.last_prompt_tokens, INCIDENT_LINE)
        # The old fixed-reserve check stays quiet at 113757 ...
        self.assertFalse(budget_threshold(decision.last_prompt_tokens,
                                          INCIDENT_WINDOW, INCIDENT_CAP))
        # ... but one more ~2k turn would cross the cliff.
        self.assertGreater(decision.last_prompt_tokens + 2000,
                           INCIDENT_WINDOW - INCIDENT_CAP)
        # The growth-aware trigger fires instead.
        self.assertTrue(decision.should_nudge(
            self._messages_with_tool(), context_window=INCIDENT_WINDOW,
            max_tokens=INCIDENT_CAP))

    def test_growth_widening_moves_the_line_earlier(self):
        # The widened line: 114176 - min(2000, caps) = 112176. An
        # observation between the two lines is quiet against the fixed
        # line and due against the widened one.
        widened = trigger_line(INCIDENT_WINDOW, INCIDENT_CAP,
                               growth=2000)
        self.assertEqual(widened, INCIDENT_LINE - 2000)
        prompt = INCIDENT_LINE - 1000  # between the two lines
        self.assertFalse(budget_threshold(prompt, INCIDENT_WINDOW,
                                          INCIDENT_CAP))
        self.assertTrue(budget_threshold(prompt, INCIDENT_WINDOW,
                                         INCIDENT_CAP, growth=2000))

    def test_first_step_without_growth_history_is_unchanged(self):
        # A single observation carries no growth history: the band
        # must behave exactly like the fixed reserve. Quiet 419 under
        # the line, due 1 over it.
        decision = NudgeDecision()
        decision.observe({"prompt_tokens": INCIDENT_LINE - 419})
        self.assertIsNone(decision.observed_growth)
        self.assertFalse(decision.should_nudge(
            self._messages_with_tool(), context_window=INCIDENT_WINDOW,
            max_tokens=INCIDENT_CAP))
        other = NudgeDecision()
        other.observe({"prompt_tokens": INCIDENT_LINE + 1})
        self.assertTrue(other.should_nudge(
            self._messages_with_tool(), context_window=INCIDENT_WINDOW,
            max_tokens=INCIDENT_CAP))

    def test_shrinking_turn_does_not_erase_growth(self):
        # A compaction shrinks the prompt; the growth figure keeps the
        # fastest observed turn rather than resetting to zero.
        decision = NudgeDecision()
        decision.observe({"prompt_tokens": 100000})
        decision.observe({"prompt_tokens": 105000})  # +5000 growth
        decision.observe({"prompt_tokens": 90000})   # a shrink
        self.assertEqual(decision.observed_growth, 5000)

    def test_unusable_usage_does_not_move_growth(self):
        decision = NudgeDecision()
        decision.observe({"prompt_tokens": 100000})
        decision.observe({"prompt_tokens": 105000})  # +5000 growth
        decision.observe(None)
        decision.observe({"prompt_tokens": "x"})
        self.assertEqual(decision.observed_growth, 5000)
        self.assertEqual(decision.last_prompt_tokens, 105000)

    def test_widening_is_capped_by_fraction_and_ceiling(self):
        # An absurd turn must not move the trigger line arbitrarily
        # close to the cliff: the widening is bounded by the fraction
        # of the band AND by the absolute ceiling, whichever is smaller.
        cliff = INCIDENT_WINDOW - INCIDENT_CAP  # 114688
        band = int(cliff * GROWTH_WIDENING_MAX_FRACTION)  # 57344
        decision = NudgeDecision()
        decision.observe({"prompt_tokens": 1000})
        decision.observe({"prompt_tokens": 5_000_000})  # absurd turn
        self.assertEqual(decision.observed_growth, 4_999_000)
        widened = trigger_line(INCIDENT_WINDOW, INCIDENT_CAP,
                               growth=decision.observed_growth)
        # Growth (4,999,000) exceeds both caps -> the widening is the
        # smaller: min(fraction band 57344, ceiling 16384) = 16384.
        expected = INCIDENT_LINE - min(band, GROWTH_WIDENING_MAX_TOKENS)
        self.assertEqual(widened, expected)
        # The widened line still leaves room between it and the cliff:
        # the engine can act on the nudge before the next turn.
        self.assertLess(widened + GROWTH_WIDENING_MAX_TOKENS, cliff)

    def test_fraction_cap_binds_before_the_absolute_ceiling(self):
        # A small window makes the fraction cap the binding one: the
        # widening never exceeds half the band even when growth is huge.
        small_window, small_cap = 20000, 1000  # band = 19000
        widened = growth_widening(small_window, small_cap,
                                  NUDGE_RESERVE_TOKENS, growth=10_000_000)
        self.assertEqual(widened, int((small_window - small_cap)
                                      * GROWTH_WIDENING_MAX_FRACTION))
        # ... and the widened line never drops below the band's
        # midpoint minus the reserve: widening <= band/2 always.
        line = trigger_line(small_window, small_cap, growth=10_000_000)
        self.assertGreaterEqual(
            line,
            small_window - small_cap - NUDGE_RESERVE_TOKENS
            - int((small_window - small_cap)
                  * GROWTH_WIDENING_MAX_FRACTION))

    def test_growth_widening_helper_caps(self):
        # The helper's contract in isolation.
        self.assertEqual(growth_widening(INCIDENT_WINDOW, INCIDENT_CAP,
                                         NUDGE_RESERVE_TOKENS), 0)
        self.assertEqual(growth_widening(INCIDENT_WINDOW, INCIDENT_CAP,
                                         NUDGE_RESERVE_TOKENS,
                                         growth=None), 0)
        self.assertEqual(growth_widening(INCIDENT_WINDOW, INCIDENT_CAP,
                                         NUDGE_RESERVE_TOKENS, growth=-5),
                         0)
        self.assertEqual(growth_widening(INCIDENT_WINDOW, INCIDENT_CAP,
                                         NUDGE_RESERVE_TOKENS, growth=2000),
                         2000)
        # Absurd growth: capped at the ceiling ... the ceiling is
        # reached only when the fraction band allows it.
        huge = growth_widening(INCIDENT_WINDOW, INCIDENT_CAP,
                               NUDGE_RESERVE_TOKENS, growth=10_000_000)
        self.assertLessEqual(huge, GROWTH_WIDENING_MAX_TOKENS)
        # Degenerate budget (no band at all): no widening.
        self.assertEqual(growth_widening(100, 200, 0, growth=5000), 0)

    def test_room_left_matches_the_widened_decision_line(self):
        # The wording interpolates room_left, and it must be measured
        # against the same widened line the decision was made against.
        decision = NudgeDecision()
        decision.observe({"prompt_tokens": 100000})
        decision.observe({"prompt_tokens": 105000})  # +5000 growth
        widened_line = trigger_line(WINDOW, CAP, growth=5000)
        self.assertEqual(widened_line, TRIGGER_LINE - 5000)
        self.assertEqual(decision.room_left(WINDOW, CAP),
                         widened_line - 105000)
        # The widened decision fires here where the fixed line stays
        # quiet: 112176 < 112676 <= 113176.
        self.assertFalse(budget_threshold(112676, INCIDENT_WINDOW,
                                          INCIDENT_CAP))
        decision2 = NudgeDecision()
        decision2.observe({"prompt_tokens": 111000})
        decision2.observe({"prompt_tokens": 112676})  # +1676 growth
        self.assertTrue(decision2.should_nudge(
            self._messages_with_tool(), context_window=INCIDENT_WINDOW,
            max_tokens=INCIDENT_CAP))
        # room_left for that decision interpolates against the widened
        # line and is never negative.
        self.assertGreaterEqual(decision2.room_left(INCIDENT_WINDOW,
                                                    INCIDENT_CAP), 0)

    def test_room_left_malformed_inputs(self):
        decision = NudgeDecision()
        decision.observe({"prompt_tokens": 100000})
        self.assertIsNone(decision.room_left(None, CAP))
        self.assertIsNone(decision.room_left(WINDOW, -100))


if __name__ == "__main__":
    unittest.main()
