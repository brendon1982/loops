"""Tests for :mod:`shared.context_stats`.

Covers the builder's math (known window/cap/growth -> exact trigger
line, cliff, room, percentages), its agreement with the pieces the
nudge already uses (:func:`shared.context_pressure.trigger_line`,
:meth:`shared.context_nudge.NudgeDecision.room_left`), the
malformed-input contract (None fields, never crashes, never invented
zeros), the estimated-usage composition (None reported, known delta),
and the tool spec's shape.
"""

import sys
import unittest
from pathlib import Path

# Allow running this module directly (`python shared/tests/test_context_stats.py`)
# as well as via discovery from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

# Import the pressure parent FIRST: importing the nudge module first
# hits the circular import documented at the end of
# shared.context_pressure (the parent re-exports the nudge module).
from shared.context_pressure import NudgeDecision
from shared.context_pressure import (
    NUDGE_RESERVE_TOKENS,
    budget_limit,
    trigger_line,
)
from shared.context_stats import (
    CONTEXT_WINDOW_STATS_TOOL_NAME,
    CONTEXT_WINDOW_STATS_TOOL_SPEC,
    build_context_stats,
)

#: The budget inputs the pressure tests pin.
WINDOW = 128000
CAP = 16384


class BuilderMathTests(unittest.TestCase):
    def test_known_inputs_exact_lines_and_room(self):
        stats = build_context_stats(
            context_window=WINDOW, max_tokens=CAP,
            last_prompt_tokens=100000, observed_growth=2000,
            appended_delta_tokens=500)
        expected_line = trigger_line(WINDOW, CAP, NUDGE_RESERVE_TOKENS,
                                     growth=2000)
        expected_cliff = WINDOW - CAP
        self.assertEqual(stats["window"], WINDOW)
        self.assertEqual(stats["max_tokens"], CAP)
        self.assertEqual(stats["cliff_line"], expected_cliff)
        self.assertEqual(stats["trigger_line"], expected_line)
        estimate = 100000 + 500
        self.assertEqual(stats["estimated_current_prompt_tokens"], estimate)
        self.assertEqual(stats["room_to_cliff"], expected_cliff - estimate)
        self.assertEqual(stats["room_to_trigger"], expected_line - estimate)

    def test_room_clamps_at_zero(self):
        # The estimate is already past both lines: room is 0, not negative.
        stats = build_context_stats(
            context_window=WINDOW, max_tokens=CAP,
            last_prompt_tokens=WINDOW, observed_growth=0,
            appended_delta_tokens=0)
        self.assertEqual(stats["room_to_cliff"], 0)
        self.assertEqual(stats["room_to_trigger"], 0)

    def test_percentages_are_of_the_window(self):
        stats = build_context_stats(
            context_window=1000, max_tokens=0,
            last_prompt_tokens=500, observed_growth=0,
            appended_delta_tokens=0)
        self.assertEqual(stats["usage_percent"], 50.0)
        # Line = 1000 - 0 - 512 = 488 -> 48.8% of the window.
        self.assertEqual(stats["trigger_percent"], 48.8)

    def test_nudge_fired_flag_passes_through(self):
        stats = build_context_stats(
            context_window=WINDOW, max_tokens=CAP,
            last_prompt_tokens=100, nudge_fired=True)
        self.assertIs(stats["nudge_fired"], True)
        stats = build_context_stats(
            context_window=WINDOW, max_tokens=CAP,
            last_prompt_tokens=100)
        self.assertIs(stats["nudge_fired"], False)


class NudgeAgreementTests(unittest.TestCase):
    def test_trigger_line_matches_trigger_line_function(self):
        for growth in (0, 1500, 100000):
            with self.subTest(growth=growth):
                stats = build_context_stats(
                    context_window=WINDOW, max_tokens=CAP,
                    last_prompt_tokens=90000, observed_growth=growth)
                self.assertEqual(
                    stats["trigger_line"],
                    trigger_line(WINDOW, CAP, NUDGE_RESERVE_TOKENS,
                                 growth=growth))

    def test_room_to_trigger_matches_room_left(self):
        decision = NudgeDecision()
        decision.last_prompt_tokens = 110000
        decision.observed_growth = 2000
        stats = build_context_stats(
            context_window=WINDOW, max_tokens=CAP,
            last_prompt_tokens=decision.last_prompt_tokens,
            observed_growth=decision.observed_growth,
            appended_delta_tokens=0)
        self.assertEqual(
            stats["room_to_trigger"],
            decision.room_left(WINDOW, CAP, NUDGE_RESERVE_TOKENS))

    def test_cliff_matches_budget_limit(self):
        stats = build_context_stats(
            context_window=WINDOW, max_tokens=CAP,
            last_prompt_tokens=100)
        self.assertEqual(stats["cliff_line"], budget_limit(WINDOW, CAP))


class EstimatedUsageTests(unittest.TestCase):
    def test_no_report_means_no_estimate(self):
        stats = build_context_stats(
            context_window=WINDOW, max_tokens=CAP,
            last_prompt_tokens=None, observed_growth=None,
            appended_delta_tokens=300)
        self.assertIsNone(stats["last_reported_prompt_tokens"])
        self.assertIsNone(stats["estimated_current_prompt_tokens"])
        self.assertIsNone(stats["room_to_cliff"])
        self.assertIsNone(stats["room_to_trigger"])
        self.assertIsNone(stats["usage_percent"])
        # The window-side lines still compute (not malformed).
        self.assertEqual(stats["trigger_line"],
                         trigger_line(WINDOW, CAP, NUDGE_RESERVE_TOKENS))
        self.assertEqual(stats["cliff_line"], WINDOW - CAP)
        # The trigger line is a window-side figure, so its percentage
        # of the window is computable even without a report.
        self.assertEqual(
            stats["trigger_percent"],
            round(trigger_line(WINDOW, CAP, NUDGE_RESERVE_TOKENS)
                  / WINDOW * 100, 1))

    def test_known_report_plus_delta_composes(self):
        stats = build_context_stats(
            context_window=WINDOW, max_tokens=CAP,
            last_prompt_tokens=80000, observed_growth=None,
            appended_delta_tokens=1200)
        self.assertEqual(stats["estimated_current_prompt_tokens"], 81200)

    def test_negative_delta_does_not_shrink_below_report(self):
        stats = build_context_stats(
            context_window=WINDOW, max_tokens=CAP,
            last_prompt_tokens=80000, appended_delta_tokens=-50)
        self.assertEqual(stats["estimated_current_prompt_tokens"], 80000)

    def test_zero_report_is_a_real_zero(self):
        stats = build_context_stats(
            context_window=WINDOW, max_tokens=CAP,
            last_prompt_tokens=0, appended_delta_tokens=0)
        self.assertEqual(stats["last_reported_prompt_tokens"], 0)
        self.assertEqual(stats["estimated_current_prompt_tokens"], 0)


class MalformedInputTests(unittest.TestCase):
    def test_unusable_window_or_cap_yields_none_fields(self):
        for bad in (None, "abc", 0, -5):
            with self.subTest(window=bad):
                stats = build_context_stats(
                    context_window=bad, max_tokens=CAP,
                    last_prompt_tokens=100)
                self.assertIsNone(stats["window"])
                self.assertIsNone(stats["max_tokens"])
                self.assertIsNone(stats["trigger_line"])
                self.assertIsNone(stats["cliff_line"])
                self.assertIsNone(stats["room_to_cliff"])
                self.assertIsNone(stats["room_to_trigger"])
                self.assertIsNone(stats["usage_percent"])
                self.assertIsNone(stats["trigger_percent"])

        stats = build_context_stats(
            context_window=WINDOW, max_tokens="abc",
            last_prompt_tokens=100)
        self.assertIsNone(stats["cliff_line"])
        self.assertIsNone(stats["trigger_line"])

    def test_malformed_inputs_never_crash(self):
        # Every input garbage at once: the contract is None fields.
        stats = build_context_stats(
            context_window="junk", max_tokens=None,
            last_prompt_tokens="nope", observed_growth="also-nope",
            appended_delta_tokens="?", reserve=None)
        self.assertIsInstance(stats, dict)
        for key, value in stats.items():
            if key == "nudge_fired":
                self.assertIsInstance(value, bool)
            else:
                self.assertIsNone(value, f"{key} should be None, got {value!r}")


class ToolSpecTests(unittest.TestCase):
    def test_spec_shape(self):
        spec = CONTEXT_WINDOW_STATS_TOOL_SPEC
        self.assertEqual(spec["type"], "function")
        function = spec["function"]
        self.assertEqual(function["name"], CONTEXT_WINDOW_STATS_TOOL_NAME)
        self.assertEqual(function["name"], "context_window_stats")
        self.assertIsInstance(function["description"], str)
        self.assertGreater(len(function["description"]), 0)
        parameters = function["parameters"]
        self.assertEqual(parameters["type"], "object")
        self.assertEqual(parameters["properties"], {})
        # No parameters means nothing required — never a hidden one.
        self.assertNotIn("required", parameters)


if __name__ == "__main__":
    unittest.main()
