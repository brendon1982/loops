#!/usr/bin/env python3
"""Unit tests for the RalphMan loop settings module (ralphman/settings.py).

Run with:  python -m unittest ralphman.tests.test_settings -v
"""

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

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

    def test_defaults_copies_are_independent(self):
        a = loop_settings.default_settings()
        a["maxSteps"] = 1
        self.assertEqual(loop_settings.default_settings()["maxSteps"], 250)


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

    def test_range_checks_mirror_ralph(self):
        cases = [
            ({"maxIterations": 0}, "Max iterations"),
            ({"maxSteps": 0}, "Max steps"),
            ({"progressSteps": 0}, "Progress steps"),
            ({"commandTimeout": 0}, "Command timeout"),
            ({"maxOutput": 499}, "Max output"),
            ({"interval": -1}, "Interval"),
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
