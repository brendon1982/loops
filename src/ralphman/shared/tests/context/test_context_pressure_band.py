"""Growth-aware band tests for :mod:`shared.context_pressure`.

Split out of ``test_context_pressure.py`` (the budget/reserve and
nudge-state-machine tests stay there): the band widens by observed
per-turn growth (the incident it fixes), the widening is capped by
fraction and ceiling, and ``room_left`` is measured against the same
widened line the decision was made against. Every test is preserved
from the monolith verbatim except for the line-position constants,
which moved with the band-percentage reserve; shared fixtures live in
``context_pressure_helpers``.
"""

import sys
import unittest
from pathlib import Path

# Allow running this module directly (`python shared/tests/context/test_context_pressure_band.py`)
# as well as via discovery from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from shared.tests.context.context_pressure_helpers import (
    CAP,
    INCIDENT_ANCHOR,
    INCIDENT_CAP,
    INCIDENT_LINE,
    INCIDENT_WINDOW,
    NUDGE_RESERVE_TOKENS,
    TRIGGER_LINE,
    WINDOW,
    messages_with_tool,
    setUpModule,  # noqa: F401 (per-module network guard)
    tearDownModule,  # noqa: F401
)
from shared.context_pressure import (
    GROWTH_WIDENING_MAX_FRACTION,
    GROWTH_WIDENING_MAX_TOKENS,
    NudgeDecision,
    budget_threshold,
    effective_reserve,
    growth_widening,
    trigger_line,
)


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
        return messages_with_tool()

    def test_replay_of_the_skipped_band_incident(self):
        # The incident numbers: 75-step-style run, window 131072,
        # cap 16384, turns growing ~2k tokens, last observation
        # 113757. The old fixed-512 line (114176) stayed 419 tokens
        # under it and one more 2k turn crossed the cliff (114688).
        # The band-percentage reserve (3% of the 114688 band = 3440)
        # pulls the fixed line to 111248: the anchor now sits OVER
        # the line and the nudge fires on the fixed band alone, with
        # no growth history needed.
        decision = NudgeDecision()
        decision.observe({"prompt_tokens": 101757})
        decision.observe({"prompt_tokens": 103757})  # +2000 growth
        decision.observe({"prompt_tokens": 107757})  # +4000 growth
        decision.observe({"prompt_tokens": 111757})  # +4000 growth
        decision.observe({"prompt_tokens": 113757})  # +2000 growth
        self.assertEqual(decision.observed_growth, 4000)
        self.assertGreater(decision.last_prompt_tokens, INCIDENT_LINE)
        # The old fixed-512 check stayed quiet at 113757 ...
        self.assertFalse(budget_threshold(
            decision.last_prompt_tokens, INCIDENT_WINDOW, INCIDENT_CAP,
            reserve=NUDGE_RESERVE_TOKENS))
        # ... but one more ~2k turn would cross the cliff.
        self.assertGreater(decision.last_prompt_tokens + 2000,
                           INCIDENT_WINDOW - INCIDENT_CAP)
        # The derived-reserve band fires — even with no growth history.
        self.assertTrue(decision.should_nudge(
            self._messages_with_tool(), context_window=INCIDENT_WINDOW,
            max_tokens=INCIDENT_CAP))
        fresh = NudgeDecision()
        fresh.observe({"prompt_tokens": INCIDENT_ANCHOR})
        self.assertIsNone(fresh.observed_growth)
        self.assertTrue(fresh.should_nudge(
            self._messages_with_tool(), context_window=INCIDENT_WINDOW,
            max_tokens=INCIDENT_CAP))

    def test_growth_widening_moves_the_line_earlier(self):
        # The widened line: 111248 - min(2000, caps) = 109248. An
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

    def test_first_step_without_growth_history_widens_by_nothing(self):
        # A single observation carries no growth history: the band
        # behaves exactly like the fixed-reserve line (widening is
        # growth-driven, not reserve-driven). Quiet 1 under the line,
        # due 1 over it.
        decision = NudgeDecision()
        decision.observe({"prompt_tokens": INCIDENT_LINE - 1})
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
        # the widened line cannot be pushed below the fraction cap,
        # so the engine can always act on the nudge before the next
        # turn (widening <= band/2 always).
        self.assertLess(widened + GROWTH_WIDENING_MAX_TOKENS, cliff)
        self.assertGreaterEqual(widened,
                                INCIDENT_WINDOW - INCIDENT_CAP - band)

    def test_fraction_cap_binds_before_the_absolute_ceiling(self):
        # A small window makes the fraction cap the binding one: the
        # widening never exceeds half the band even when growth is huge.
        small_window, small_cap = 20000, 1000  # band = 19000
        widened = growth_widening(small_window, small_cap,
                                  effective_reserve(small_window, small_cap),
                                  growth=10_000_000)
        self.assertEqual(widened, int((small_window - small_cap)
                                      * GROWTH_WIDENING_MAX_FRACTION))
        # ... and the widened line never drops below the band's
        # midpoint minus the reserve: widening <= band/2 always.
        line = trigger_line(small_window, small_cap, growth=10_000_000)
        self.assertGreaterEqual(
            line,
            small_window - small_cap
            - effective_reserve(small_window, small_cap)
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
        self.assertLess(widened_line, 105000)  # the anchor jumped the line
        # room_left clamps at 0 rather than reporting a negative gap.
        self.assertEqual(decision.room_left(WINDOW, CAP), 0)
        # The widened decision fires here where the fixed line stays
        # quiet: incident fixed line 111248, an anchor of 110676 under
        # it is quiet; one +1676 turn widens the line to 109572 and
        # the same anchor is due against the widened one.
        quiet_prompt = 110676
        self.assertFalse(budget_threshold(quiet_prompt, INCIDENT_WINDOW,
                                          INCIDENT_CAP))
        decision2 = NudgeDecision()
        decision2.observe({"prompt_tokens": quiet_prompt - 1676})
        decision2.observe({"prompt_tokens": quiet_prompt})  # +1676 growth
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
