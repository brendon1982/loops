#!/usr/bin/env python3
"""Default-value tests for the RalphMan settings module.

Split out of the former ``ralphman/tests/test_settings.py``.

Run with:  python -m unittest ralphman.tests.settings.test_settings_defaults -v
"""

import json
import os
import sys
import unittest

# Shared test bootstrap: the sanctioned path setup.
from ralphman.testing import bootstrap  # noqa: F401
from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import ralphman.settings as loop_settings
settings = loop_settings  # noqa: F811  # noqa
import ralphman.shared.prompts as shared_prompts


class DefaultSettingsTest(unittest.TestCase):
    def test_defaults_match_the_old_ralph_cmd_flags(self):
        defaults = loop_settings.default_settings()
        self.assertEqual(defaults["maxIterations"], 100)
        self.assertEqual(defaults["maxSteps"], 250)
        self.assertEqual(defaults["progressSteps"], 5)
        self.assertEqual(defaults["maxOutput"], 102400)
        self.assertTrue(defaults["verbose"])
        self.assertEqual(defaults["readImageMaxSizeMB"], 10)
        self.assertEqual(defaults["baseUrl"], "http://127.0.0.1:8080/v1")
        self.assertEqual(defaults["model"], "")
        self.assertEqual(defaults["commandTimeout"], 120)
        self.assertEqual(defaults["interval"], 1)
        self.assertIn("RalphMan chat", defaults["chatSystemPrompt"])

    def test_chat_system_prompt_default_carries_no_hardcoded_tool_guidance(self):
        # The default chat prompt keeps only its role text: the
        # registry-driven tool-precedence nudge is appended at prompt
        # build time and is the single source of tool guidance, so the
        # old hardcoded paragraphs must not live in the default.
        prompt = loop_settings.default_settings()["chatSystemPrompt"]
        self.assertIn("RalphMan chat", prompt)
        self.assertIn("shared task board", prompt)
        self.assertIn("chat_rename", prompt)
        self.assertNotIn("Prefer the file tools over shell equivalents",
                         prompt)
        self.assertNotIn("Tree-sitter code tools", prompt)
        self.assertNotIn("2-3 searches", prompt)

    def test_no_prompt_source_carries_the_old_tool_guidance(self):
        # The registry-driven tool-precedence nudge is the single
        # source of tool guidance: no prompt source may still carry
        # the old hardcoded paragraphs. The live settings file is
        # checked too (it is the override layer); when it is absent
        # the check covers the defaults only.
        markers = (
            "Prefer the file tools over shell equivalents",
            "Prefer `read_file`, `write_file`, and `edit_file` over shell",
            "Tree-sitter code tools over text search",
            "2-3 searches",
            "Read whole regions, not fragments",
        )
        defaults = loop_settings.default_settings()
        sources = {
            "chatSystemPrompt": defaults["chatSystemPrompt"],
            "loopPrompt": defaults["loopPrompt"],
        }
        settings_file = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "data", "settings.json")
        if os.path.exists(settings_file):
            with open(settings_file, encoding="utf-8") as f:
                live = json.load(f)
            for key in ("chatSystemPrompt", "loopPrompt"):
                if isinstance(live.get(key), str):
                    sources["settings.json:%s" % key] = live[key]
        for name, text in sources.items():
            for marker in markers:
                self.assertNotIn(
                    marker, text,
                    "%s still carries the old guidance: %r" % (name, marker))

    def test_every_prompt_copy_quotes_the_condensation_notice_verbatim(self):
        # Every loop-prompt copy must name the condensation notice the
        # way ``ProgressStore.read_for_prompt`` actually renders it, so
        # the model's recovery instruction matches the marker it sees.
        # The leading "[The progress record exceeds the prompt limit"
        # is the verbatim prefix of the real notice; a copy that drifts
        # from it would tell the model to look for the wrong marker.
        marker = "[The progress record exceeds the prompt limit"
        sources = {
            "shared DEFAULT_PROMPT": shared_prompts.DEFAULT_PROMPT,
            "defaults loopPrompt": loop_settings.default_settings()[
                "loopPrompt"],
        }
        for name, text in sources.items():
            self.assertIn(marker, text,
                          "%s does not quote the condensation notice "
                          "verbatim" % name)

    def test_provider_default(self):
        """The API provider defaults to the openai-compatible dialect."""
        defaults = loop_settings.default_settings()
        self.assertEqual(defaults["provider"], "openai-compatible")

    def test_date_format_default_is_empty(self):
        """The date format defaults to the browser-locale rendering."""
        defaults = loop_settings.default_settings()
        self.assertEqual(defaults["dateFormat"], "")

    def test_thinking_level_defaults(self):
        """The three thinking-level keys default to "auto" (unset)."""
        defaults = loop_settings.default_settings()
        self.assertEqual(defaults["loopThinkingLevel"], "auto")
        self.assertEqual(defaults["chatThinkingLevel"], "auto")
        self.assertEqual(defaults["subagentThinkingLevel"], "auto")

    def test_anthropic_thinking_budget_defaults_mirror_the_module(self):
        """The budget defaults are the fallback values in
        ``shared/reasoning.ANTHROPIC_BUDGETS`` (low/medium/high)."""
        from ralphman.shared import reasoning as shared_reasoning
        defaults = loop_settings.default_settings()
        self.assertEqual(
            defaults["anthropicThinkingBudgetLow"],
            shared_reasoning.ANTHROPIC_BUDGETS["low"])
        self.assertEqual(
            defaults["anthropicThinkingBudgetMedium"],
            shared_reasoning.ANTHROPIC_BUDGETS["medium"])
        self.assertEqual(
            defaults["anthropicThinkingBudgetHigh"],
            shared_reasoning.ANTHROPIC_BUDGETS["high"])

    def test_board_limit_defaults(self):
        defaults = loop_settings.default_settings()
        self.assertEqual(defaults["boardQueryLimit"], 100)
        self.assertEqual(defaults["boardSearchLimit"], 20)

    def test_board_tool_max_chars_default(self):
        defaults = loop_settings.default_settings()
        self.assertEqual(defaults["boardToolMaxChars"], 32000)

    def test_tool_policy_block_default(self):
        """The toolPolicy block defaults: the cross-tool ceiling and
        the progress-read cap at their chain defaults, an empty
        per-tool override map, and the flat key it supersedes kept
        (the fallback the chain reads while the block is absent)."""
        defaults = loop_settings.default_settings()
        self.assertEqual(defaults["toolPolicy"], {
            "resultCeiling": {"chars": 32000, "tools": {}},
            "progressRead": {"chars": 102400},
        })
        self.assertEqual(defaults["boardToolMaxChars"], 32000)

    def test_chat_image_max_size_default(self):
        defaults = loop_settings.default_settings()
        self.assertEqual(defaults["chatImageMaxSizeMB"], 10)

    def test_progress_prompt_limit_default(self):
        defaults = loop_settings.default_settings()
        self.assertEqual(defaults["progressPromptLimit"], 20000)

    def test_context_window_default(self):
        """The context window defaults to 128000 tokens."""
        defaults = loop_settings.default_settings()
        self.assertEqual(defaults["contextWindow"], 128000)

    def test_compact_at_percent_is_gone(self):
        """The removed context-pressure threshold stays removed.

        The trigger is now derived from the token budget (window minus
        the response cap minus a reserve), so the key must not come
        back through defaults; validation ignores unknown keys, so a
        legacy payload carrying it cannot resurrect it either.
        """
        defaults = loop_settings.default_settings()
        self.assertNotIn("compactAtPercent", defaults)
        validated = loop_settings.validate_settings({"compactAtPercent": 80})
        self.assertNotIn("compactAtPercent", validated)

    def test_compact_summary_max_chars_default(self):
        """The compact summary cap defaults to the tool module's cap."""
        defaults = loop_settings.default_settings()
        self.assertEqual(defaults["compactSummaryMaxChars"], 8000)

    def test_compact_summary_max_chars_must_be_int(self):
        """compactSummaryMaxChars rejects non-int values."""
        for bad in ("8000", True, 1.5):
            with self.assertRaises(ValueError):
                loop_settings.validate_settings(
                    {"compactSummaryMaxChars": bad})

    def test_compact_summary_max_chars_range(self):
        """compactSummaryMaxChars must be at least 1000."""
        for bad in (0, 999, -5):
            with self.assertRaises(ValueError) as ctx:
                loop_settings.validate_settings(
                    {"compactSummaryMaxChars": bad})
            self.assertIn("Compact summary max chars", str(ctx.exception))
        for good in (1000, 8000, 64000):
            result = loop_settings.validate_settings(
                {"compactSummaryMaxChars": good})
            self.assertEqual(result["compactSummaryMaxChars"], good)


    def test_search_setting_defaults(self):
        """The search knobs default to the tool constants."""
        defaults = loop_settings.default_settings()
        self.assertEqual(defaults["searchSkipDirs"],
                         [".git", "__pycache__", "node_modules", ".ralph"])
        self.assertEqual(defaults["searchContextLines"], 5)
        self.assertEqual(defaults["searchMaxMatches"], 20)
        self.assertEqual(defaults["searchLineMaxChars"], 500)

    def test_resolve_effort_maps_the_stored_setting(self):
        """``resolve_effort``: the three consumers' shared conversion.

        "auto"/None/missing -> unset (``None``: no reasoning field on
        the wire); every enumeration level passes through verbatim,
        including the explicit disable spelling "none"; unknown values
        are drift bugs and raise.
        """
        from ralphman.shared.reasoning import (
            REASONING_EFFORTS,
            UnknownReasoningEffortError,
            resolve_effort,
        )
        self.assertIsNone(resolve_effort("auto"))
        self.assertIsNone(resolve_effort(None))
        for level in REASONING_EFFORTS:
            self.assertEqual(resolve_effort(level), level)
        with self.assertRaises(UnknownReasoningEffortError):
            resolve_effort("ultra")

    def test_defaults_copies_are_independent(self):
        a = loop_settings.default_settings()
        a["maxSteps"] = 1
        self.assertEqual(loop_settings.default_settings()["maxSteps"], 250)
        a["searchSkipDirs"].append("build")
        self.assertNotIn(
            "build", loop_settings.default_settings()["searchSkipDirs"])


if __name__ == "__main__":
    unittest.main()
