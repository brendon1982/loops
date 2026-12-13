#!/usr/bin/env python3
"""Default-value tests for the RalphMan settings module.

Split out of the former ``ralphman/tests/test_settings.py``.

Run with:  python -m unittest ralphman.tests.test_settings_defaults -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "migrations"))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import settings as loop_settings  # noqa: E402


class DefaultSettingsTest(unittest.TestCase):
    def test_defaults_match_the_old_ralph_cmd_flags(self):
        defaults = loop_settings.default_settings()
        self.assertEqual(defaults["maxIterations"], 100)
        self.assertEqual(defaults["maxSteps"], 250)
        self.assertEqual(defaults["progressSteps"], 5)
        self.assertEqual(defaults["maxOutput"], 102400)
        self.assertTrue(defaults["verbose"])
        self.assertEqual(defaults["baseUrl"], "http://127.0.0.1:8080/v1")
        self.assertEqual(defaults["model"], "")
        self.assertEqual(defaults["commandTimeout"], 120)
        self.assertEqual(defaults["interval"], 1)
        self.assertIn("RalphMan chat", defaults["chatSystemPrompt"])

    def test_chat_system_prompt_default_carries_tool_guidance(self):
        # The reworded default chat prompt names the Tree-sitter code
        # tools and the fragmented-read rule (goal: reword the chat
        # system prompt to match the loop prompt's tool guidance).
        prompt = loop_settings.default_settings()["chatSystemPrompt"]
        for name in ("code_outline", "code_symbol_at", "code_search_def",
                     "code_search_node", "code_edit_node"):
            self.assertIn(name, prompt)
        self.assertIn("read_file(path, start_line, end_line)", prompt)
        self.assertIn("whole region", prompt)
        self.assertIn("search_file", prompt)
        self.assertIn("2-3 searches", prompt)

    def test_review_pipeline_defaults_carry_tool_guidance(self):
        # The default review step prompts append the tool-usage
        # guidance (goal: add tool-usage guidance to the review
        # pipeline prompts): the review steps always supply a
        # non-empty systemPrompt, so the loop's DEFAULT_PROMPT
        # guidance never reaches them unless it is in the step text.
        from settings.defaults import REVIEW_TOOL_GUIDANCE
        pipeline = loop_settings.default_settings()["reviewPipeline"]
        for step in pipeline:
            prompt = step["systemPrompt"]
            self.assertTrue(prompt.endswith(REVIEW_TOOL_GUIDANCE))
            for name in ("code_outline", "code_symbol_at",
                         "code_search_def", "code_search_node",
                         "code_edit_node"):
                self.assertIn(name, prompt)
            self.assertIn("search_file", prompt)
            self.assertIn("2-3 searches", prompt)
            self.assertIn("whole region", prompt)
        # The role-specific text is intact (appended, not replaced).
        by_name = {step["name"]: step["systemPrompt"] for step in pipeline}
        self.assertIn("architecture reviewer", by_name["architecture"])
        self.assertIn("code reviewer", by_name["code"])

    def test_board_limit_defaults(self):
        defaults = loop_settings.default_settings()
        self.assertEqual(defaults["boardQueryLimit"], 100)
        self.assertEqual(defaults["boardSearchLimit"], 20)

    def test_progress_prompt_limit_default(self):
        defaults = loop_settings.default_settings()
        self.assertEqual(defaults["progressPromptLimit"], 20000)

    def test_context_window_default(self):
        """The context window defaults to 128000 tokens."""
        defaults = loop_settings.default_settings()
        self.assertEqual(defaults["contextWindow"], 128000)

    def test_compact_at_percent_default(self):
        """Goal F4: the nudge threshold defaults to 80 percent."""
        defaults = loop_settings.default_settings()
        self.assertEqual(defaults["compactAtPercent"], 80)

    def test_compact_at_percent_must_be_int(self):
        """Goal F4: compactAtPercent rejects non-int values."""
        for bad in ("80", True, 1.5):
            with self.assertRaises(ValueError):
                loop_settings.validate_settings(
                    {"compactAtPercent": bad})

    def test_compact_at_percent_range(self):
        """Goal F4: compactAtPercent must be between 1 and 100."""
        for bad in (0, 101, -5):
            with self.assertRaises(ValueError) as ctx:
                loop_settings.validate_settings(
                    {"compactAtPercent": bad})
            self.assertIn("Compact at percent", str(ctx.exception))
        for good in (1, 80, 100):
            result = loop_settings.validate_settings(
                {"compactAtPercent": good})
            self.assertEqual(result["compactAtPercent"], good)

    def test_search_setting_defaults(self):
        """The search knobs default to the tool constants."""
        defaults = loop_settings.default_settings()
        self.assertEqual(defaults["searchSkipDirs"],
                         [".git", "__pycache__", "node_modules", ".ralph"])
        self.assertEqual(defaults["searchContextLines"], 5)
        self.assertEqual(defaults["searchMaxMatches"], 20)
        self.assertEqual(defaults["searchLineMaxChars"], 500)

    def test_review_pipeline_defaults(self):
        defaults = loop_settings.default_settings()
        self.assertEqual(defaults["maxPipelineRounds"], 5)
        pipeline = defaults["reviewPipeline"]
        self.assertIsInstance(pipeline, list)
        self.assertGreaterEqual(len(pipeline), 2)
        names = [step["name"] for step in pipeline]
        self.assertIn("architecture", names)
        self.assertIn("code", names)
        for step in pipeline:
            self.assertTrue(step["systemPrompt"].strip())
            self.assertEqual(step["progressSteps"], 5)

    def test_defaults_copies_are_independent(self):
        a = loop_settings.default_settings()
        a["maxSteps"] = 1
        self.assertEqual(loop_settings.default_settings()["maxSteps"], 250)
        a["reviewPipeline"].append({"name": "x"})
        self.assertNotIn("x", [s["name"]
                               for s in loop_settings.default_settings()["reviewPipeline"]])


if __name__ == "__main__":
    unittest.main()
