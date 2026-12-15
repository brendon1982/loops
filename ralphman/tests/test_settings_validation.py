#!/usr/bin/env python3
"""Validation tests for the RalphMan settings module.

Split out of the former ``ralphman/tests/test_settings.py``.

Run with:  python -m unittest ralphman.tests.test_settings_validation -v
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


class ValidateSettingsTest(unittest.TestCase):
    def test_missing_keys_fall_back_to_defaults(self):
        result = loop_settings.validate_settings({"maxSteps": 5})
        self.assertEqual(result["maxSteps"], 5)
        self.assertEqual(result["maxIterations"], 100)

    def test_unknown_keys_are_ignored(self):
        result = loop_settings.validate_settings({"nonsense": 1})
        self.assertNotIn("nonsense", result)

    def test_model_is_trimmed(self):
        result = loop_settings.validate_settings({"model": "  gpt-x  "})
        self.assertEqual(result["model"], "gpt-x")

    def test_non_dict_rejected(self):
        with self.assertRaises(ValueError):
            loop_settings.validate_settings([])

    def test_model_must_be_string(self):
        with self.assertRaises(ValueError):
            loop_settings.validate_settings({"model": 5})

    def test_base_url_must_be_http_url(self):
        for bad in ("", "ftp://x", "not-a-url", 5):
            with self.assertRaises(ValueError):
                loop_settings.validate_settings({"baseUrl": bad})

    def test_provider_must_be_a_known_choice(self):
        for bad in ("", "anthropicic", "OPENAI-COMPATIBLE", 5, True, None):
            with self.assertRaises(ValueError) as ctx:
                loop_settings.validate_settings({"provider": bad})
            self.assertIn("Provider", str(ctx.exception))

    def test_provider_accepts_both_choices(self):
        for good in ("openai-compatible", "anthropic"):
            result = loop_settings.validate_settings({"provider": good})
            self.assertEqual(result["provider"], good)

    def test_provider_falls_back_to_default_when_missing(self):
        result = loop_settings.validate_settings({"maxSteps": 5})
        self.assertEqual(result["provider"], "openai-compatible")

    def test_int_fields_must_be_integers(self):
        for field in ("maxIterations", "maxSteps", "progressSteps", "maxOutput"):
            with self.assertRaises(ValueError):
                loop_settings.validate_settings({field: "10"})
            with self.assertRaises(ValueError):
                loop_settings.validate_settings({field: True})

    def test_board_limit_fields_must_be_integers(self):
        for field in ("boardQueryLimit", "boardSearchLimit"):
            with self.assertRaises(ValueError):
                loop_settings.validate_settings({field: "10"})
            with self.assertRaises(ValueError):
                loop_settings.validate_settings({field: True})
            with self.assertRaises(ValueError):
                loop_settings.validate_settings({field: 0})

    def test_chat_image_max_size_must_be_int_and_at_least_1(self):
        for bad in ("10", True, 1.5):
            with self.assertRaises(ValueError):
                loop_settings.validate_settings(
                    {"chatImageMaxSizeMB": bad})
        with self.assertRaises(ValueError):
            loop_settings.validate_settings({"chatImageMaxSizeMB": 0})
        ok = loop_settings.validate_settings(
            {"chatImageMaxSizeMB": 1})
        self.assertEqual(ok["chatImageMaxSizeMB"], 1)

    def test_read_image_max_size_must_be_int_and_at_least_1(self):
        for bad in ("10", True, 1.5):
            with self.assertRaises(ValueError):
                loop_settings.validate_settings(
                    {"readImageMaxSizeMB": bad})
        with self.assertRaises(ValueError) as ctx:
            loop_settings.validate_settings({"readImageMaxSizeMB": 0})
        self.assertIn("Read image max size", str(ctx.exception))
        ok = loop_settings.validate_settings(
            {"readImageMaxSizeMB": 1})
        self.assertEqual(ok["readImageMaxSizeMB"], 1)

    def test_progress_prompt_limit_must_be_int_and_at_least_1000(self):
        for bad in ("1000", True, 1.5):
            with self.assertRaises(ValueError):
                loop_settings.validate_settings(
                    {"progressPromptLimit": bad})
        with self.assertRaises(ValueError):
            loop_settings.validate_settings({"progressPromptLimit": 999})
        ok = loop_settings.validate_settings(
            {"progressPromptLimit": 1000})
        self.assertEqual(ok["progressPromptLimit"], 1000)

    def test_search_skip_dirs_must_be_a_list_of_non_empty_strings(self):
        for bad in (".git", {}, 5):
            with self.assertRaises(ValueError):
                loop_settings.validate_settings({"searchSkipDirs": bad})
        for bad in ([""], ["  "], [5], [None]):
            with self.assertRaises(ValueError):
                loop_settings.validate_settings({"searchSkipDirs": bad})

    def test_search_skip_dirs_empty_list_is_allowed(self):
        result = loop_settings.validate_settings({"searchSkipDirs": []})
        self.assertEqual(result["searchSkipDirs"], [])

    def test_search_skip_dirs_entries_are_trimmed(self):
        result = loop_settings.validate_settings(
            {"searchSkipDirs": ["  .git  ", "build"]})
        self.assertEqual(result["searchSkipDirs"], [".git", "build"])

    def test_search_int_fields_must_be_integers(self):
        for field in ("searchContextLines", "searchMaxMatches",
                      "searchLineMaxChars"):
            with self.assertRaises(ValueError):
                loop_settings.validate_settings({field: "10"})
            with self.assertRaises(ValueError):
                loop_settings.validate_settings({field: True})

    def test_search_int_range_checks(self):
        cases = [
            ({"searchContextLines": -1}, "Search context lines"),
            ({"searchMaxMatches": 0}, "Search max matches"),
            ({"searchLineMaxChars": 49}, "Search line max chars"),
        ]
        for data, message in cases:
            with self.assertRaises(ValueError) as ctx:
                loop_settings.validate_settings(data)
            self.assertIn(message, str(ctx.exception))
        ok = loop_settings.validate_settings(
            {"searchContextLines": 0, "searchMaxMatches": 1,
             "searchLineMaxChars": 50})
        self.assertEqual(ok["searchContextLines"], 0)
        self.assertEqual(ok["searchMaxMatches"], 1)
        self.assertEqual(ok["searchLineMaxChars"], 50)

    def test_float_fields_must_be_numbers(self):
        for field in ("commandTimeout", "interval"):
            with self.assertRaises(ValueError):
                loop_settings.validate_settings({field: "10"})

    def test_verbose_must_be_bool(self):
        with self.assertRaises(ValueError):
            loop_settings.validate_settings({"verbose": "yes"})

    def test_chat_system_prompt_defaults_to_the_builtin(self):
        result = loop_settings.validate_settings({})
        self.assertIn("RalphMan chat", result["chatSystemPrompt"])

    def test_chat_system_prompt_is_trimmed(self):
        result = loop_settings.validate_settings(
            {"chatSystemPrompt": "  be terse  "})
        self.assertEqual(result["chatSystemPrompt"], "be terse")

    def test_chat_system_prompt_must_be_string(self):
        with self.assertRaises(ValueError):
            loop_settings.validate_settings({"chatSystemPrompt": 5})

    def test_chat_system_prompt_may_be_empty(self):
        result = loop_settings.validate_settings({"chatSystemPrompt": ""})
        self.assertEqual(result["chatSystemPrompt"], "")

    def test_loop_prompt_defaults_to_the_builtin(self):
        result = loop_settings.validate_settings({})
        self.assertIn("You are Ralph", result["loopPrompt"])

    def test_loop_prompt_default_carries_the_progress_discipline(self):
        # The default prompt must tell the loop to keep the
        # progress record small and to run the recovery procedure when
        # the condensation notice appears.
        result = loop_settings.validate_settings({})
        prompt = result["loopPrompt"]
        self.assertIn("Keep the progress record under the prompt limit",
                      prompt)
        self.assertIn("condense older", prompt)
        # The copy must quote the notice the way the progress store
        # actually renders it (verbatim prefix of the real notice).
        self.assertIn("[The progress record exceeds the prompt limit",
                      prompt)
        self.assertIn("progress_update", prompt)

    def test_legacy_loop_prompt_is_the_verbatim_old_default(self):
        # The legacy text must NOT carry the progress-discipline rule,
        # otherwise verbatim-old rows could never be recognised.
        self.assertNotIn("Keep the progress record under the prompt limit",
                         loop_settings.LEGACY_LOOP_PROMPT)
        self.assertIn("You are Ralph", loop_settings.LEGACY_LOOP_PROMPT)

    def test_loop_prompt_is_trimmed(self):
        result = loop_settings.validate_settings(
            {"loopPrompt": "  do the thing  "})
        self.assertEqual(result["loopPrompt"], "do the thing")

    def test_loop_prompt_must_be_string(self):
        with self.assertRaises(ValueError):
            loop_settings.validate_settings({"loopPrompt": 5})

    def test_loop_prompt_must_not_be_empty(self):
        for bad in ("", "   "):
            with self.assertRaises(ValueError):
                loop_settings.validate_settings({"loopPrompt": bad})

    def test_loop_prompt_length_cap(self):
        with self.assertRaises(ValueError):
            loop_settings.validate_settings(
                {"loopPrompt": "x" * (loop_settings.LOOP_PROMPT_MAX + 1)})
        ok = loop_settings.validate_settings(
            {"loopPrompt": "x" * loop_settings.LOOP_PROMPT_MAX})
        self.assertEqual(len(ok["loopPrompt"]), loop_settings.LOOP_PROMPT_MAX)

    def test_max_pipeline_rounds_must_be_int(self):
        for bad in ("5", True, 1.5):
            with self.assertRaises(ValueError):
                loop_settings.validate_settings({"maxPipelineRounds": bad})

    def test_max_pipeline_rounds_must_be_positive(self):
        with self.assertRaises(ValueError):
            loop_settings.validate_settings({"maxPipelineRounds": 0})

    def test_review_pipeline_must_be_a_list(self):
        for bad in ("[]", {}, 5):
            with self.assertRaises(ValueError):
                loop_settings.validate_settings({"reviewPipeline": bad})

    def test_review_pipeline_step_must_be_object(self):
        with self.assertRaises(ValueError):
            loop_settings.validate_settings({"reviewPipeline": ["code"]})

    def test_review_pipeline_step_requires_name(self):
        for bad in ({"systemPrompt": "x"}, {"name": "", "systemPrompt": "x"},
                    {"name": "  ", "systemPrompt": "x"},
                    {"name": 5, "systemPrompt": "x"}):
            with self.assertRaises(ValueError):
                loop_settings.validate_settings({"reviewPipeline": [bad]})

    def test_review_pipeline_step_requires_system_prompt(self):
        for bad in ({"name": "x"}, {"name": "x", "systemPrompt": ""},
                    {"name": "x", "systemPrompt": "  "},
                    {"name": "x", "systemPrompt": 5}):
            with self.assertRaises(ValueError):
                loop_settings.validate_settings({"reviewPipeline": [bad]})

    def test_review_pipeline_step_model_must_be_string(self):
        with self.assertRaises(ValueError):
            loop_settings.validate_settings(
                {"reviewPipeline": [{"name": "x", "systemPrompt": "y",
                                     "model": 5}]})

    def test_review_pipeline_step_caps_must_be_positive_ints(self):
        for field in ("maxIterations", "maxSteps"):
            for bad in ("5", True, 0, -1):
                with self.assertRaises(ValueError):
                    loop_settings.validate_settings(
                        {"reviewPipeline": [{"name": "x",
                                             "systemPrompt": "y",
                                             field: bad}]})

    def test_review_pipeline_step_progress_steps_must_be_ints(self):
        for bad in ("5", True, 1.5):
            with self.assertRaises(ValueError):
                loop_settings.validate_settings(
                    {"reviewPipeline": [{"name": "x",
                                         "systemPrompt": "y",
                                         "progressSteps": bad}]})

    def test_review_pipeline_step_progress_steps_must_be_non_negative(self):
        with self.assertRaises(ValueError) as ctx:
            loop_settings.validate_settings(
                {"reviewPipeline": [{"name": "x",
                                     "systemPrompt": "y",
                                     "progressSteps": -1}]})
        self.assertIn("progressSteps", str(ctx.exception))

    def test_review_pipeline_step_progress_steps_zero_allowed(self):
        result = loop_settings.validate_settings(
            {"reviewPipeline": [{"name": "x", "systemPrompt": "y",
                                 "progressSteps": 0}]})
        self.assertEqual(result["reviewPipeline"][0]["progressSteps"], 0)

    def test_review_pipeline_step_progress_steps_must_be_below_max_steps(self):
        with self.assertRaises(ValueError) as ctx:
            loop_settings.validate_settings(
                {"reviewPipeline": [{"name": "x", "systemPrompt": "y",
                                     "maxSteps": 10,
                                     "progressSteps": 10}]})
        self.assertIn("maxSteps", str(ctx.exception))
        # One below maxSteps is fine.
        result = loop_settings.validate_settings(
            {"reviewPipeline": [{"name": "x", "systemPrompt": "y",
                                 "maxSteps": 10,
                                 "progressSteps": 9}]})
        self.assertEqual(result["reviewPipeline"][0]["progressSteps"], 9)

    def test_review_pipeline_is_normalised_on_save(self):
        result = loop_settings.validate_settings({"reviewPipeline": [
            {"name": "  code  ", "systemPrompt": "  be terse  ",
             "model": "  m1  "}]})
        self.assertEqual(result["reviewPipeline"], [
            {"name": "code", "systemPrompt": "be terse", "model": "m1"}])

    def test_review_pipeline_empty_list_is_allowed(self):
        result = loop_settings.validate_settings({"reviewPipeline": []})
        self.assertEqual(result["reviewPipeline"], [])

    def test_range_checks_mirror_ralph(self):
        cases = [
            ({"maxIterations": 0}, "Max iterations"),
            ({"maxSteps": 0}, "Max steps"),
            ({"progressSteps": 0}, "Progress steps"),
            ({"commandTimeout": 0}, "Command timeout"),
            ({"maxOutput": 499}, "Max output"),
            ({"interval": -1}, "Interval"),
            ({"contextWindow": 0}, "Context window"),
        ]
        for data, message in cases:
            with self.assertRaises(ValueError) as ctx:
                loop_settings.validate_settings(data)
            self.assertIn(message, str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
