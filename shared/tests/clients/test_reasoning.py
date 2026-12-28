"""Tests for ``shared.reasoning``: the effort enumeration and the
per-dialect translation functions. Pure unit tests — no network, no
clients involved.
"""

import sys
import unittest
from pathlib import Path

# Allow running this module directly
# (`python shared/tests/clients/test_reasoning.py`) as well as via discovery
# from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent.parent))

from shared import reasoning


class EnumerationTests(unittest.TestCase):
    def test_effort_levels(self):
        self.assertEqual(reasoning.REASONING_EFFORTS,
                         ("none", "low", "medium", "high"))

    def test_budget_map_covers_every_enabled_level(self):
        enabled = [level for level in reasoning.REASONING_EFFORTS
                   if level != "none"]
        self.assertEqual(sorted(reasoning.ANTHROPIC_BUDGETS),
                         sorted(enabled))


class OpenAITranslationTests(unittest.TestCase):
    def test_every_level_maps_to_flat_reasoning_effort(self):
        for level in reasoning.REASONING_EFFORTS:
            with self.subTest(level=level):
                self.assertEqual(
                    reasoning.openai_reasoning_fields(level),
                    {"reasoning_effort": level})

    def test_none_level_uses_the_disable_spelling(self):
        # The OpenAI-compatible public API's disable spelling is the
        # string "none"; it is passed as-is.
        self.assertEqual(reasoning.openai_reasoning_fields("none"),
                         {"reasoning_effort":
                          reasoning.OPENAI_DISABLE})

    def test_unknown_effort_raises_with_valid_levels(self):
        with self.assertRaises(reasoning.UnknownReasoningEffortError) as ctx:
            reasoning.openai_reasoning_fields("extreme")
        message = str(ctx.exception)
        self.assertIn("extreme", message)
        for level in reasoning.REASONING_EFFORTS:
            self.assertIn(repr(level), message)


class AnthropicTranslationTests(unittest.TestCase):
    def setUp(self):
        # A max_tokens comfortably above every placeholder budget.
        self.max_tokens = 32000

    def test_enabled_levels_map_to_thinking_budget_blocks(self):
        for level, budget in reasoning.ANTHROPIC_BUDGETS.items():
            with self.subTest(level=level):
                self.assertEqual(
                    reasoning.anthropic_reasoning_fields(
                        level, self.max_tokens),
                    {"thinking": {"type": "enabled",
                                  "budget_tokens": budget}})

    def test_none_level_maps_to_disabled_block(self):
        self.assertEqual(
            reasoning.anthropic_reasoning_fields("none", self.max_tokens),
            {"thinking": {"type": "disabled"}})

    def test_budget_at_max_tokens_raises(self):
        budget = reasoning.ANTHROPIC_BUDGETS["medium"]
        with self.assertRaises(ValueError) as ctx:
            reasoning.anthropic_reasoning_fields("medium", budget)
        self.assertIn("budget_tokens", str(ctx.exception))
        self.assertIn("max_tokens", str(ctx.exception))

    def test_budget_above_max_tokens_raises(self):
        with self.assertRaises(ValueError):
            reasoning.anthropic_reasoning_fields(
                "high", reasoning.ANTHROPIC_BUDGETS["high"] - 1)

    def test_unknown_effort_raises(self):
        with self.assertRaises(reasoning.UnknownReasoningEffortError):
            reasoning.anthropic_reasoning_fields("ultra", self.max_tokens)


class AnthropicBudgetOverrideTests(unittest.TestCase):
    """The injected ``budgets`` mapping: overrides reach the wire and
    the budget<max_tokens constraint fires against the override."""

    OVERRIDE = {"low": 1111, "medium": 2222, "high": 3333}

    def test_overridden_budgets_reach_the_wire(self):
        for level, budget in self.OVERRIDE.items():
            with self.subTest(level=level):
                self.assertEqual(
                    reasoning.anthropic_reasoning_fields(
                        level, 32000, budgets=self.OVERRIDE),
                    {"thinking": {"type": "enabled",
                                  "budget_tokens": budget}})

    def test_default_argument_matches_the_module_constant(self):
        # No budgets argument == the module defaults, byte-identical
        # to the pre-override behaviour.
        self.assertEqual(
            reasoning.anthropic_reasoning_fields("high", 32000),
            reasoning.anthropic_reasoning_fields(
                "high", 32000, budgets=reasoning.ANTHROPIC_BUDGETS))

    def test_overridden_budget_at_max_tokens_raises(self):
        with self.assertRaises(ValueError) as ctx:
            reasoning.anthropic_reasoning_fields(
                "medium", self.OVERRIDE["medium"],
                budgets=self.OVERRIDE)
        self.assertIn(str(self.OVERRIDE["medium"]), str(ctx.exception))

    def test_overridden_budget_above_max_tokens_raises(self):
        with self.assertRaises(ValueError):
            reasoning.anthropic_reasoning_fields(
                "high", self.OVERRIDE["high"] - 1,
                budgets=self.OVERRIDE)

    def test_none_level_ignores_the_override(self):
        self.assertEqual(
            reasoning.anthropic_reasoning_fields(
                "none", 32000, budgets=self.OVERRIDE),
            {"thinking": {"type": "disabled"}})


class BudgetResolverTests(unittest.TestCase):
    """``default_anthropic_budgets``: settings keys -> budget map."""

    def test_settings_values_become_the_map(self):
        self.assertEqual(
            reasoning.default_anthropic_budgets(
                {"anthropicThinkingBudgetLow": 10,
                 "anthropicThinkingBudgetMedium": 20,
                 "anthropicThinkingBudgetHigh": 30}),
            {"low": 10, "medium": 20, "high": 30})

    def test_missing_keys_fall_back_per_level(self):
        self.assertEqual(
            reasoning.default_anthropic_budgets(
                {"anthropicThinkingBudgetLow": 10}),
            {"low": 10,
             "medium": reasoning.ANTHROPIC_BUDGETS["medium"],
             "high": reasoning.ANTHROPIC_BUDGETS["high"]})

    def test_uncoercible_values_fall_back_per_level(self):
        self.assertEqual(
            reasoning.default_anthropic_budgets(
                {"anthropicThinkingBudgetLow": "not-a-number",
                 "anthropicThinkingBudgetMedium": None}),
            {"low": reasoning.ANTHROPIC_BUDGETS["low"],
             "medium": reasoning.ANTHROPIC_BUDGETS["medium"],
             "high": reasoning.ANTHROPIC_BUDGETS["high"]})

    def test_none_settings_is_the_full_default_map(self):
        self.assertEqual(reasoning.default_anthropic_budgets(None),
                         dict(reasoning.ANTHROPIC_BUDGETS))


class TemperatureResolutionTests(unittest.TestCase):
    def test_unset_reasoning_passes_temperature_through(self):
        self.assertIsNone(reasoning.resolve_temperature(None, None))
        self.assertEqual(
            reasoning.resolve_temperature(0, None), 0)
        self.assertEqual(
            reasoning.resolve_temperature(0.7, None), 0.7)

    def test_enabled_reasoning_omits_temperature(self):
        # Anthropic's extended thinking requires temperature 1: with
        # any reasoning effort the temperature field is dropped,
        # whatever the caller supplied.
        for level in reasoning.REASONING_EFFORTS:
            with self.subTest(level=level):
                self.assertIsNone(
                    reasoning.resolve_temperature(0, level))
                self.assertIsNone(
                    reasoning.resolve_temperature(0.7, level))
                self.assertIsNone(
                    reasoning.resolve_temperature(None, level))


if __name__ == "__main__":
    unittest.main()
