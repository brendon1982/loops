#!/usr/bin/env python3
"""Unit tests for the RalphMan loop settings module (ralphman/settings.py).

Run with:  python -m unittest ralphman.tests.test_settings -v
"""

import json
import os
import sys
import tempfile
import unittest
from dataclasses import fields

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
# The workspace root hosts the ``ralph`` package and the ``ralphman``
# package the parity test reads (the server runs from the workspace
# root, so this mirrors production).
sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "migrations"))

import settings as loop_settings  # noqa: E402
from ralphman.loop.settings import Settings  # noqa: E402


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

    def test_board_limit_defaults(self):
        defaults = loop_settings.default_settings()
        self.assertEqual(defaults["boardQueryLimit"], 100)
        self.assertEqual(defaults["boardSearchLimit"], 20)

    def test_progress_prompt_limit_default(self):
        defaults = loop_settings.default_settings()
        self.assertEqual(defaults["progressPromptLimit"], 20000)

    def test_context_window_default(self):
        """Goal 48: the context window defaults to 128000 tokens."""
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
        """Goal 54: the search knobs default to the tool constants."""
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

    def test_defaults_copies_are_independent(self):
        a = loop_settings.default_settings()
        a["maxSteps"] = 1
        self.assertEqual(loop_settings.default_settings()["maxSteps"], 250)
        a["reviewPipeline"].append({"name": "x"})
        self.assertNotIn("x", [s["name"]
                               for s in loop_settings.default_settings()["reviewPipeline"]])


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
        # Goal 18: the default prompt must tell the loop to keep the
        # progress record small and to run the recovery procedure when
        # the truncation marker appears.
        result = loop_settings.validate_settings({})
        prompt = result["loopPrompt"]
        self.assertIn("Keep the progress record under the prompt limit",
                      prompt)
        self.assertIn("condense older", prompt)
        self.assertIn("truncation marker", prompt)
        self.assertIn("progress_update", prompt)

    def test_legacy_loop_prompt_is_the_verbatim_old_default(self):
        # The legacy text must NOT carry the goal-18 discipline rule,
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


class SettingsStoreTest(unittest.TestCase):
    """The SettingsStore abstraction is the only settings data access."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "settings.json")
        self.addCleanup(self.tmp.cleanup)

    def test_missing_file_returns_defaults(self):
        store = loop_settings.SettingsStore(path=self.path)
        self.assertEqual(store.load(), loop_settings.default_settings())

    def test_save_then_load_roundtrip(self):
        store = loop_settings.SettingsStore(path=self.path)
        data = {"model": "m1", "maxIterations": 3, "verbose": False,
                "chatSystemPrompt": "You are terse."}
        saved = store.save(data)
        self.assertEqual(saved["model"], "m1")
        self.assertEqual(saved["maxIterations"], 3)
        self.assertFalse(saved["verbose"])
        self.assertEqual(saved["chatSystemPrompt"], "You are terse.")
        loaded = store.load()
        self.assertEqual(loaded, saved)
        self.assertEqual(loaded["chatSystemPrompt"], "You are terse.")

    def test_context_window_roundtrip(self):
        """Goal 48: contextWindow survives a save/load round-trip."""
        store = loop_settings.SettingsStore(path=self.path)
        saved = store.save({"contextWindow": 64000})
        self.assertEqual(saved["contextWindow"], 64000)
        self.assertEqual(store.load()["contextWindow"], 64000)

    def test_save_writes_valid_json(self):
        store = loop_settings.SettingsStore(path=self.path)
        store.save({"maxSteps": 7})
        with open(self.path, "r", encoding="utf-8") as fh:
            on_disk = json.load(fh)
        self.assertEqual(on_disk["maxSteps"], 7)

    def test_save_rejects_invalid_values_and_leaves_file_untouched(self):
        store = loop_settings.SettingsStore(path=self.path)
        store.save({"maxSteps": 7})
        with self.assertRaises(ValueError):
            store.save({"maxSteps": 0})
        self.assertEqual(store.load()["maxSteps"], 7)

    def test_corrupt_file_raises(self):
        store = loop_settings.SettingsStore(path=self.path)
        with open(self.path, "w", encoding="utf-8") as fh:
            fh.write("{not json")
        with self.assertRaises(ValueError):
            store.load()

    def test_file_with_unknown_keys_is_cleaned_on_load(self):
        store = loop_settings.SettingsStore(path=self.path)
        with open(self.path, "w", encoding="utf-8") as fh:
            json.dump({"maxSteps": 9, "junk": True}, fh)
        loaded = store.load()
        self.assertEqual(loaded["maxSteps"], 9)
        self.assertNotIn("junk", loaded)

    def test_path_attribute_exposes_resolved_path(self):
        store = loop_settings.SettingsStore(path=self.path)
        self.assertEqual(store.path, self.path)

    def test_default_store_uses_settings_file(self):
        store = loop_settings.SettingsStore()
        self.assertEqual(store.path, loop_settings.SETTINGS_FILE)

    def test_instance_store_uses_suffixed_path(self):
        store = loop_settings.SettingsStore(instance="beta")
        self.assertEqual(store.path, loop_settings.settings_path("beta"))
        self.assertTrue(store.path.endswith("settings-beta.json"))

    def test_instance_store_roundtrip_is_isolated(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, ignore_errors=True))
        alpha = loop_settings.SettingsStore(
            path=os.path.join(tmp, "settings-alpha.json"))
        beta = loop_settings.SettingsStore(
            path=os.path.join(tmp, "settings-beta.json"))
        alpha.save({"maxSteps": 3})
        self.assertEqual(beta.load(), loop_settings.default_settings())
        self.assertEqual(alpha.load()["maxSteps"], 3)

    def test_review_pipeline_roundtrip(self):
        store = loop_settings.SettingsStore(path=self.path)
        pipeline = [{"name": "code", "systemPrompt": "be terse",
                     "model": "m1", "maxIterations": 3}]
        saved = store.save({"reviewPipeline": pipeline,
                            "maxPipelineRounds": 2})
        self.assertEqual(saved["reviewPipeline"], pipeline)
        self.assertEqual(saved["maxPipelineRounds"], 2)
        self.assertEqual(store.load(), saved)

    def test_save_rejects_bad_pipeline_and_leaves_file_untouched(self):
        store = loop_settings.SettingsStore(path=self.path)
        store.save({"maxPipelineRounds": 3})
        with self.assertRaises(ValueError):
            store.save({"reviewPipeline": [{"name": "x"}],
                        "maxPipelineRounds": 9})
        loaded = store.load()
        self.assertEqual(loaded["maxPipelineRounds"], 3)
        self.assertEqual(loaded["reviewPipeline"],
                         loop_settings.default_settings()["reviewPipeline"])

    def test_save_creates_missing_directories(self):
        nested = os.path.join(self.tmp.name, "sub", "dir", "settings.json")
        store = loop_settings.SettingsStore(path=nested)
        store.save({"maxSteps": 5})
        self.assertTrue(os.path.isfile(nested))
        self.assertEqual(store.load()["maxSteps"], 5)


class BuildRalphArgsTest(unittest.TestCase):
    def test_defaults_build_expected_flags(self):
        args = loop_settings.build_ralph_args(loop_settings.default_settings())
        self.assertEqual(args, [
            "--base-url", "http://127.0.0.1:8080/v1",
            "--max-iterations", "100",
            "--max-steps", "250",
            "--progress-steps", "5",
            "--command-timeout", "120",
            "--max-output", "102400",
            "--max-tokens", "16384",
            "--context-window", "128000",
            "--poll-interval", "0.25",
            "--kill-grace-timeout", "5.0",
            "--taskkill-timeout", "10.0",
            "--max-write-size", "1000000",
            "--max-edit-hunks", "50",
            "--search-skip-dirs", ".git,__pycache__,node_modules,.ralph",
            "--search-context-lines", "5",
            "--search-max-matches", "20",
            "--search-line-max-chars", "500",
            "--interval", "1",
            "--verbose",
        ])

    def test_empty_model_omits_the_flag(self):
        settings = loop_settings.default_settings()
        settings["model"] = ""
        args = loop_settings.build_ralph_args(settings)
        self.assertNotIn("--model", args)

    def test_model_flag_included_when_set(self):
        settings = loop_settings.default_settings()
        settings["model"] = "gpt-x"
        args = loop_settings.build_ralph_args(settings)
        self.assertIn("--model", args)
        self.assertEqual(args[args.index("--model") + 1], "gpt-x")

    def test_verbose_false_omits_the_flag(self):
        settings = loop_settings.default_settings()
        settings["verbose"] = False
        args = loop_settings.build_ralph_args(settings)
        self.assertNotIn("--verbose", args)

    def test_custom_values_flow_through(self):
        settings = loop_settings.default_settings()
        settings.update({"maxIterations": 5, "maxSteps": 6,
                         "progressSteps": 3, "commandTimeout": 30,
                         "maxOutput": 5000, "interval": 0.5})
        args = loop_settings.build_ralph_args(settings)
        self.assertEqual(args[args.index("--max-iterations") + 1], "5")
        self.assertEqual(args[args.index("--max-steps") + 1], "6")
        self.assertEqual(args[args.index("--progress-steps") + 1], "3")
        self.assertEqual(args[args.index("--command-timeout") + 1], "30")
        self.assertEqual(args[args.index("--max-output") + 1], "5000")
        self.assertEqual(args[args.index("--interval") + 1], "0.5")

    def test_new_tool_settings_flow_through(self):
        settings = loop_settings.default_settings()
        settings.update({
            "maxTokens": 4096,
            "contextWindow": 64000,
            "pollInterval": 0.5,
            "killGraceTimeout": 2.0,
            "taskkillTimeout": 3.0,
            "maxWriteSize": 2048,
            "maxEditHunks": 7,
        })
        args = loop_settings.build_ralph_args(settings)
        self.assertEqual(args[args.index("--max-tokens") + 1], "4096")
        self.assertEqual(args[args.index("--context-window") + 1], "64000")
        self.assertEqual(args[args.index("--poll-interval") + 1], "0.5")
        self.assertEqual(args[args.index("--kill-grace-timeout") + 1], "2.0")
        self.assertEqual(args[args.index("--taskkill-timeout") + 1], "3.0")
        self.assertEqual(args[args.index("--max-write-size") + 1], "2048")
        self.assertEqual(args[args.index("--max-edit-hunks") + 1], "7")

    def test_search_settings_flow_through(self):
        settings = loop_settings.default_settings()
        settings.update({
            "searchSkipDirs": [".git", "build"],
            "searchContextLines": 3,
            "searchMaxMatches": 50,
            "searchLineMaxChars": 200,
        })
        args = loop_settings.build_ralph_args(settings)
        self.assertEqual(args[args.index("--search-skip-dirs") + 1],
                         ".git,build")
        self.assertEqual(args[args.index("--search-context-lines") + 1], "3")
        self.assertEqual(args[args.index("--search-max-matches") + 1], "50")
        self.assertEqual(args[args.index("--search-line-max-chars") + 1],
                         "200")


class ResolveReviewPipelineTest(unittest.TestCase):
    """The resolver is layered-ready but global-only for now."""

    def test_returns_the_global_layer(self):
        settings = loop_settings.default_settings()
        resolved = loop_settings.resolve_review_pipeline(settings)
        self.assertEqual(resolved, settings["reviewPipeline"])

    def test_feature_argument_is_accepted_but_ignored(self):
        settings = loop_settings.default_settings()
        self.assertEqual(
            loop_settings.resolve_review_pipeline(settings, feature="f1"),
            settings["reviewPipeline"])

    def test_missing_key_yields_empty_list(self):
        self.assertEqual(loop_settings.resolve_review_pipeline({}), [])

    def test_result_is_a_fresh_normalised_copy(self):
        settings = loop_settings.default_settings()
        resolved = loop_settings.resolve_review_pipeline(settings)
        resolved[0]["name"] = "mutated"
        self.assertNotEqual(settings["reviewPipeline"][0]["name"], "mutated")

    def test_malformed_pipeline_raises(self):
        with self.assertRaises(ValueError):
            loop_settings.resolve_review_pipeline(
                {"reviewPipeline": [{"name": "x"}]})


class ChannelParityTest(unittest.TestCase):
    """Every loop knob must exist in all three configuration channels.

    A key present in one channel but missing from another must fail here,
    not silently at runtime. The channels are:

    * ``ralphman/loop/settings.py`` ``Settings`` (engine path),
    * ``ralphman/settings.py`` ``DEFAULTS`` (feeder path / settings.json),
    * ``ralph/cli.py`` flags + ``RALPH_*`` env vars (standalone path).
    """

    # Settings field -> (ralphman DEFAULTS key, CLI flag, env var).
    EXPECTED = {
        "max_iterations": ("maxIterations", "--max-iterations",
                           "RALPH_MAX_ITERATIONS"),
        "max_steps": ("maxSteps", "--max-steps", "RALPH_MAX_STEPS"),
        "progress_steps": ("progressSteps", "--progress-steps",
                           "RALPH_PROGRESS_STEPS"),
        "command_timeout": ("commandTimeout", "--command-timeout",
                            "RALPH_COMMAND_TIMEOUT"),
        "max_output": ("maxOutput", "--max-output", "RALPH_MAX_OUTPUT"),
        "max_tokens": ("maxTokens", "--max-tokens", "RALPH_MAX_TOKENS"),
        "context_window": ("contextWindow", "--context-window",
                           "RALPH_CONTEXT_WINDOW"),
        "poll_interval": ("pollInterval", "--poll-interval",
                          "RALPH_POLL_INTERVAL"),
        "kill_grace_timeout": ("killGraceTimeout", "--kill-grace-timeout",
                               "RALPH_KILL_GRACE_TIMEOUT"),
        "taskkill_timeout": ("taskkillTimeout", "--taskkill-timeout",
                             "RALPH_TASKKILL_TIMEOUT"),
        "max_write_size": ("maxWriteSize", "--max-write-size",
                           "RALPH_MAX_WRITE_SIZE"),
        "max_edit_hunks": ("maxEditHunks", "--max-edit-hunks",
                           "RALPH_MAX_EDIT_HUNKS"),
        "search_skip_dirs": ("searchSkipDirs", "--search-skip-dirs",
                             "RALPH_SEARCH_SKIP_DIRS"),
        "search_context_lines": ("searchContextLines", "--search-context-lines",
                                 "RALPH_SEARCH_CONTEXT_LINES"),
        "search_max_matches": ("searchMaxMatches", "--search-max-matches",
                               "RALPH_SEARCH_MAX_MATCHES"),
        "search_line_max_chars": ("searchLineMaxChars",
                                  "--search-line-max-chars",
                                  "RALPH_SEARCH_LINE_MAX_CHARS"),
        "interval": ("interval", "--interval", "RALPH_INTERVAL"),
    }

    def test_every_expected_field_exists_in_all_channels(self):
        settings_fields = {f.name for f in fields(Settings)}
        defaults = loop_settings.default_settings()
        cli_source = self._cli_source()
        for field_name, (defaults_key, flag, env_var) in self.EXPECTED.items():
            with self.subTest(field=field_name):
                self.assertIn(field_name, settings_fields,
                              "Settings is missing the field")
                self.assertIn(defaults_key, defaults,
                              "ralphman DEFAULTS is missing the key")
                self.assertIn('"%s"' % flag, cli_source,
                              "ralph/cli.py is missing the flag")
                self.assertIn('"%s"' % env_var, cli_source,
                              "ralph/cli.py is missing the env var")

    # Fields that intentionally have no ralphman/CLI counterpart:
    # ``model``/``base_url``/``api_key`` are fed through other channels
    # (``--model``/``--base-url`` flags and the settings file itself), and
    # the duplicate ladder / retry knobs are engine-internal.
    EXEMPT = {
        "model", "base_url", "api_key",
        "duplicate_warn_at", "duplicate_block_at", "duplicate_stop_at",
        "max_truncated_tool_call_retries",
        # Engine-internal: the scheduler passes the board DB path from
        # ``ralphman/paths.py`` directly; it is not a user-facing knob.
        "board_path",
        # ``loopPrompt`` (the loop's instruction text) is a long-form
        # setting with no CLI counterpart: it is impractical to pass a
        # multi-kilobyte prompt through a command-line flag, and the v2
        # engine path (the only consumer) reads it from the settings
        # store / board DB, never from ``ralph/cli.py``. The parity
        # check therefore covers it only in ``ralphman/settings.py``
        # (DEFAULTS + validation + UI), not in the CLI channel.
        "loop_prompt",
        # ``progress_limit`` (``progressPromptLimit``) is a v2-loop-only
        # knob, following the ``boardQueryLimit`` precedent: the v2
        # engine's ``ProgressStore.read_for_prompt`` is its only
        # consumer, and the v1 loop reads PROGRESS.md with its own
        # hard-coded cap (v1 is frozen). No CLI flag/env var is added;
        # the parity check covers it in ``ralphman/settings.py``
        # (DEFAULTS + validation) and the engine ``Settings`` field.
        "progress_limit",
        # ``prompt_files`` / ``prompt_file_limit`` / ``project_guidance_hint``
        # (goal 11) are prompt-injection knobs consumed by the v2 engine
        # path via ``shared/prompt_files.py`` (wiring is goal 12),
        # following the ``progress_limit`` precedent: no CLI flag/env var
        # is added; the parity check covers them in
        # ``ralphman/settings.py`` (DEFAULTS + validation) and the engine
        # ``Settings`` fields.
        "prompt_files", "prompt_file_limit", "project_guidance_hint",
    }

    def test_expected_map_covers_all_settings_fields(self):
        # If a new knob is added to Settings without updating the map
        # above, this test fails so the parity check stays complete.
        settings_fields = {f.name for f in fields(Settings)}
        self.assertEqual(settings_fields - self.EXEMPT, set(self.EXPECTED),
                         "ChannelParityTest.EXPECTED is out of date with "
                         "ralphman/loop/settings.py")

    @staticmethod
    def _cli_source():
        # Read the frozen v1 CLI source by path: this parity check must
        # inspect ``ralph/cli.py`` without importing the v1 package (the
        # ralphman/ codebase must not depend on the v1 package).
        cli_path = os.path.join(
            os.path.dirname(os.path.dirname(
                os.path.dirname(os.path.abspath(__file__)))),
            "ralph", "cli.py")
        with open(cli_path, encoding="utf-8") as fh:
            return fh.read()


class InstanceSuffixTest(unittest.TestCase):
    def test_none_gives_empty_suffix(self):
        self.assertEqual(loop_settings.instance_suffix(None), "")

    def test_blank_name_gives_empty_suffix(self):
        self.assertEqual(loop_settings.instance_suffix("   "), "")

    def test_name_is_prefixed_with_dash(self):
        self.assertEqual(loop_settings.instance_suffix("beta"), "-beta")

    def test_unsafe_characters_are_replaced(self):
        self.assertEqual(loop_settings.instance_suffix("my inst/ance"),
                         "-my-inst-ance")

    def test_all_unsafe_name_falls_back(self):
        self.assertEqual(loop_settings.instance_suffix("///"), "-instance")


class SettingsPathTest(unittest.TestCase):
    def test_default_path_is_settings_json(self):
        path = loop_settings.settings_path()
        self.assertTrue(path.endswith("settings.json"))
        self.assertEqual(path, loop_settings.SETTINGS_FILE)
        self.assertEqual(os.path.dirname(path), loop_settings.DATA_DIR)

    def test_instance_path_is_suffixed(self):
        path = loop_settings.settings_path("beta")
        self.assertTrue(path.endswith("settings-beta.json"))
        self.assertNotEqual(path, loop_settings.SETTINGS_FILE)

    def test_suffixed_file_roundtrip(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, ignore_errors=True))
        path = os.path.join(tmp, "settings-beta.json")
        store = loop_settings.SettingsStore(path=path)
        store.save({"maxSteps": 9})
        self.assertEqual(store.load()["maxSteps"], 9)


if __name__ == "__main__":
    unittest.main()
