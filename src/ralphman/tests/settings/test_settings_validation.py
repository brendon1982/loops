#!/usr/bin/env python3
"""Validation tests for the RalphMan settings module.

Split out of the former ``ralphman/tests/test_settings.py``.

Run with:  python -m unittest ralphman.tests.settings.test_settings_validation -v
"""

import os
import sys
import unittest

# Shared test bootstrap: the sanctioned path setup.
from ralphman.testing import bootstrap  # noqa: F401
from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import ralphman.settings as loop_settings
settings = loop_settings  # noqa: F811  # noqa


class ValidateSettingsTest(unittest.TestCase):
    def test_missing_keys_fall_back_to_defaults(self):
        result = loop_settings.validate_settings({"maxSteps": 5})
        self.assertEqual(result["maxSteps"], 5)
        self.assertEqual(result["maxIterations"], 100)

    def test_unknown_keys_are_ignored(self):
        result = loop_settings.validate_settings({"nonsense": 1})
        self.assertNotIn("nonsense", result)

    # -- skills per-consumer enable maps ------------------------------

    def test_skills_defaults_to_empty_per_consumer_maps(self):
        result = loop_settings.validate_settings({"maxSteps": 5})
        self.assertEqual(result["skills"],
                         {"chat": {}, "loop": {}, "subagent": {}})

    def test_skills_map_round_trips_with_bool_coercion(self):
        # Resolver semantics: False (or the string "false", trimmed and
        # case-insensitive) disables; every other value coerces to True.
        result = loop_settings.validate_settings({"skills": {
            "chat": {
                "a-skill": False,
                "b-skill": "false",
                "c-skill": " false ",
                "d-skill": True,
                "e-skill": "true",
                "f-skill": "FALSE",
            },
        }})
        self.assertEqual(result["skills"], {"chat": {
            "a-skill": False,
            "b-skill": False,
            "c-skill": False,
            "d-skill": True,
            "e-skill": True,
            # Matched case-insensitively, per the resolver's filter.
            "f-skill": False,
        }, "loop": {}, "subagent": {}})

    def test_skills_keeps_unknown_but_safe_names(self):
        # A disabled entry may reference a skill that is not currently
        # resolvable (e.g. a built-in renamed in a future release);
        # validation keeps the name instead of dropping it.
        result = loop_settings.validate_settings(
            {"skills": {"loop": {"renamed-away": False}}})
        self.assertEqual(result["skills"],
                         {"chat": {}, "loop": {"renamed-away": False},
                          "subagent": {}})

    def test_skills_rejects_unsafe_names(self):
        for name in ["../escape", "nested/name", "C:\\evil", "", " pad "]:
            with self.assertRaises(ValueError):
                loop_settings.validate_settings(
                    {"skills": {"chat": {name: True}}})

    def test_skills_rejects_non_dict_values(self):
        with self.assertRaises(ValueError):
            loop_settings.validate_settings(
                {"skills": {"chat": ["a-skill"]}})
        with self.assertRaises(ValueError):
            loop_settings.validate_settings({"skills": {"loop": "x"}})
        with self.assertRaises(ValueError):
            loop_settings.validate_settings({"skills": "a-skill"})

    def test_skills_rejects_legacy_flat_map(self):
        # Flat name -> boolean entries carry no per-consumer
        # preference; the resolver ignores them, so validation rejects
        # them rather than persisting dead data.
        with self.assertRaises(ValueError):
            loop_settings.validate_settings(
                {"skills": {"a-skill": False}})
        with self.assertRaises(ValueError):
            loop_settings.validate_settings(
                {"skills": {"chat": {}, "unknown": {}}})

    def test_skills_accepts_subagent_map(self):
        # The third consumer round-trips like the other two, including
        # the "everything off by default" entries.
        result = loop_settings.validate_settings(
            {"skills": {"subagent": {"goal-drafting": True,
                                     "team-style": False}}})
        self.assertEqual(result["skills"], {
            "chat": {}, "loop": {},
            "subagent": {"goal-drafting": True, "team-style": False}})

    # -- skillsDir (workspace skills folder) --------------------------

    def test_skills_dir_defaults_to_dot_skills(self):
        result = loop_settings.validate_settings({"maxSteps": 5})
        self.assertEqual(result["skillsDir"], ".skills")

    def test_skills_dir_keeps_custom_value(self):
        result = loop_settings.validate_settings(
            {"skillsDir": "my-skills"})
        self.assertEqual(result["skillsDir"], "my-skills")

    def test_skills_dir_trims_and_blank_falls_back(self):
        result = loop_settings.validate_settings(
            {"skillsDir": "  my-skills  "})
        self.assertEqual(result["skillsDir"], "my-skills")
        result = loop_settings.validate_settings({"skillsDir": "   "})
        self.assertEqual(result["skillsDir"], ".skills")

    def test_skills_dir_rejects_non_string(self):
        for bad in (5, True, ["x"], {}):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    loop_settings.validate_settings(
                        {"skillsDir": bad})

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

    def test_provider_accepts_every_choice(self):
        for good in ("openai-compatible", "anthropic", "openai-responses"):
            result = loop_settings.validate_settings({"provider": good})
            self.assertEqual(result["provider"], good)

    def test_provider_falls_back_to_default_when_missing(self):
        result = loop_settings.validate_settings({"maxSteps": 5})
        self.assertEqual(result["provider"], "openai-compatible")

    # -- thinking level / Anthropic thinking budgets ------------------

    def test_thinking_levels_default_to_auto(self):
        result = loop_settings.validate_settings({"maxSteps": 5})
        self.assertEqual(result["loopThinkingLevel"], "auto")
        self.assertEqual(result["chatThinkingLevel"], "auto")
        self.assertEqual(result["subagentThinkingLevel"], "auto")

    def test_thinking_levels_accept_every_choice(self):
        for field in ("loopThinkingLevel", "chatThinkingLevel",
                      "subagentThinkingLevel"):
            for good in ("auto", "none", "low", "medium", "high"):
                result = loop_settings.validate_settings({field: good})
                self.assertEqual(result[field], good)

    def test_thinking_levels_are_trimmed(self):
        result = loop_settings.validate_settings(
            {"chatThinkingLevel": "  high  "})
        self.assertEqual(result["chatThinkingLevel"], "high")

    def test_thinking_levels_reject_unknown_values(self):
        for field in ("loopThinkingLevel", "chatThinkingLevel",
                      "subagentThinkingLevel"):
            for bad in ("", " ", "AUTO", "minimal", 5, True, None, ["low"]):
                with self.subTest(field=field, bad=bad):
                    with self.assertRaises(ValueError) as ctx:
                        loop_settings.validate_settings({field: bad})
                    self.assertIn(
                        "Thinking level must be one of: auto, none, low, "
                        "medium, high.", str(ctx.exception))

    def test_thinking_budget_defaults(self):
        result = loop_settings.validate_settings({"maxSteps": 5})
        self.assertEqual(result["anthropicThinkingBudgetLow"], 2048)
        self.assertEqual(result["anthropicThinkingBudgetMedium"], 8192)
        self.assertEqual(result["anthropicThinkingBudgetHigh"], 16384)

    def test_thinking_budgets_must_be_integers(self):
        for field in ("anthropicThinkingBudgetLow",
                      "anthropicThinkingBudgetMedium",
                      "anthropicThinkingBudgetHigh"):
            for bad in ("2048", True, 1.5):
                with self.subTest(field=field, bad=bad):
                    with self.assertRaises(ValueError):
                        loop_settings.validate_settings({field: bad})

    def test_thinking_budgets_must_be_at_least_1(self):
        for field in ("anthropicThinkingBudgetLow",
                      "anthropicThinkingBudgetMedium",
                      "anthropicThinkingBudgetHigh"):
            with self.subTest(field=field):
                with self.assertRaises(ValueError) as ctx:
                    loop_settings.validate_settings({field: 0})
                self.assertIn("Anthropic thinking budget", str(ctx.exception))
                ok = loop_settings.validate_settings({field: 1})
                self.assertEqual(ok[field], 1)

    def test_date_format_defaults_to_empty(self):
        result = loop_settings.validate_settings({"maxSteps": 5})
        self.assertEqual(result["dateFormat"], "")

    def test_date_format_accepts_every_choice(self):
        for good in ("", "iso"):
            result = loop_settings.validate_settings({"dateFormat": good})
            self.assertEqual(result["dateFormat"], good)

    def test_date_format_rejects_unknown_values(self):
        for bad in ("ISO", "locale", "unix", 5, True, None, ["iso"]):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError) as ctx:
                    loop_settings.validate_settings({"dateFormat": bad})
                self.assertIn("Date format", str(ctx.exception))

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

    def test_board_tool_max_chars_must_be_int_and_at_least_1000(self):
        # ``boardToolMaxChars`` lives in ``_INT_FIELDS``, so a string
        # value is rejected before the minimum check ever runs (the
        # default fallback is the int default, never the string).
        with self.assertRaises(ValueError):
            loop_settings.validate_settings(
                {"boardToolMaxChars": "10"})
        with self.assertRaises(ValueError):
            loop_settings.validate_settings(
                {"boardToolMaxChars": True})
        with self.assertRaises(ValueError):
            loop_settings.validate_settings(
                {"boardToolMaxChars": 1.5})
        with self.assertRaises(ValueError):
            loop_settings.validate_settings(
                {"boardToolMaxChars": 999})
        ok = loop_settings.validate_settings(
            {"boardToolMaxChars": 1000})
        self.assertEqual(ok["boardToolMaxChars"], 1000)
        for bad in ("10", True, 1.5):
            with self.assertRaises(ValueError):
                loop_settings.validate_settings(
                    {"boardToolMaxChars": bad})
        with self.assertRaises(ValueError):
            loop_settings.validate_settings({"boardToolMaxChars": 999})
        ok = loop_settings.validate_settings(
            {"boardToolMaxChars": 1000})
        self.assertEqual(ok["boardToolMaxChars"], 1000)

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
