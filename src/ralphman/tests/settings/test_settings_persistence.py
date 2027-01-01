#!/usr/bin/env python3
"""Persistence tests for the RalphMan settings module (SettingsStore).

Split out of the former ``ralphman/tests/test_settings.py``.

Run with:  python -m unittest ralphman.tests.settings.test_settings_persistence -v
"""

import json
import os
import sys
import tempfile
import unittest

# Shared test bootstrap: the sanctioned path setup.
from ralphman.testing import bootstrap  # noqa: F401
from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import ralphman.settings as loop_settings
settings = loop_settings  # noqa: F811  # noqa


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

    def test_provider_roundtrip(self):
        """provider survives a save/load round-trip."""
        store = loop_settings.SettingsStore(path=self.path)
        saved = store.save({"provider": "anthropic"})
        self.assertEqual(saved["provider"], "anthropic")
        self.assertEqual(store.load()["provider"], "anthropic")

    def test_context_window_roundtrip(self):
        """contextWindow survives a save/load round-trip."""
        store = loop_settings.SettingsStore(path=self.path)
        saved = store.save({"contextWindow": 64000})
        self.assertEqual(saved["contextWindow"], 64000)
        self.assertEqual(store.load()["contextWindow"], 64000)

    def test_skills_map_roundtrip(self):
        """The per-consumer skills enable maps survive a save/load
        round-trip."""
        store = loop_settings.SettingsStore(path=self.path)
        saved = store.save({"skills": {"chat": {"a-skill": False},
                                       "loop": {"b-skill": True},
                                       "subagent": {"c-skill": True}}})
        self.assertEqual(saved["skills"],
                         {"chat": {"a-skill": False},
                          "loop": {"b-skill": True},
                          "subagent": {"c-skill": True}})
        self.assertEqual(store.load()["skills"],
                         {"chat": {"a-skill": False},
                          "loop": {"b-skill": True},
                          "subagent": {"c-skill": True}})

    def test_skills_dir_roundtrip(self):
        """skillsDir survives a save/load round-trip."""
        store = loop_settings.SettingsStore(path=self.path)
        saved = store.save({"skillsDir": "my-skills"})
        self.assertEqual(saved["skillsDir"], "my-skills")
        self.assertEqual(store.load()["skillsDir"], "my-skills")

    def test_compact_summary_max_chars_roundtrip(self):
        """compactSummaryMaxChars survives a save/load round-trip."""
        store = loop_settings.SettingsStore(path=self.path)
        saved = store.save({"compactSummaryMaxChars": 12000})
        self.assertEqual(saved["compactSummaryMaxChars"], 12000)
        self.assertEqual(store.load()["compactSummaryMaxChars"], 12000)

    def test_tool_policy_roundtrip(self):
        """The toolPolicy block survives a save/load round-trip, with
        the flat superseded keys kept alongside it."""
        block = {"resultCeiling": {
                     "chars": 50000,
                     "tools": {"run_command": 200000, "compact": None}},
                 "progressRead": {"chars": 90000}}
        store = loop_settings.SettingsStore(path=self.path)
        saved = store.save({"toolPolicy": block, "maxOutput": 102400})
        self.assertEqual(saved["toolPolicy"], block)
        # The flat key stays readable: read-side compatibility is the
        # chain's contract until a later normalization retires it.
        self.assertEqual(saved["maxOutput"], 102400)
        self.assertEqual(store.load()["toolPolicy"], block)

    def test_legacy_file_without_tool_policy_loads_with_block_defaults(self):
        """A settings.json predating the toolPolicy block loads with the
        block at its defaults; the flat keys it supersedes keep their
        file values (the block's fallbacks)."""
        legacy = {"maxSteps": 9, "boardToolMaxChars": 5000,
                  "maxOutput": 50000, "compactSummaryMaxChars": 9000}
        store = loop_settings.SettingsStore(path=self.path)
        with open(self.path, "w", encoding="utf-8") as fh:
            json.dump(legacy, fh)
        loaded = store.load()
        self.assertEqual(loaded["maxSteps"], 9)
        defaults = loop_settings.default_settings()
        self.assertEqual(loaded["toolPolicy"], defaults["toolPolicy"])
        # The flat keys are untouched by the block's arrival: the
        # chain reads them as fallbacks until normalized.
        self.assertEqual(loaded["boardToolMaxChars"], 5000)
        self.assertEqual(loaded["maxOutput"], 50000)
        self.assertEqual(loaded["compactSummaryMaxChars"], 9000)

    def test_legacy_settings_without_compact_summary_cap_load(self):
        """A settings file predating the key loads with the default cap."""
        legacy = {"model": "m1"}
        store = loop_settings.SettingsStore(path=self.path)
        saved = store.save(legacy)
        self.assertNotIn("compactSummaryMaxChars", legacy)
        self.assertEqual(saved["compactSummaryMaxChars"], 8000)
        self.assertEqual(store.load()["compactSummaryMaxChars"], 8000)

    def test_orphan_duplicate_ladder_keys_are_tolerated_on_load_and_save(self):
        """A settings.json carrying removed duplicate-ladder keys loads
        and saves without error; the orphan keys are dropped."""
        orphans = {"duplicateDetectionEnabled": False,
                   "chatDuplicateDetectionEnabled": False,
                   "chatDuplicateStopAt": 3}
        store = loop_settings.SettingsStore(path=self.path)
        with open(self.path, "w", encoding="utf-8") as fh:
            json.dump(dict(orphans, maxSteps=9), fh)
        loaded = store.load()
        self.assertEqual(loaded["maxSteps"], 9)
        for key in orphans:
            self.assertNotIn(key, loaded)
        saved = store.save(dict(loaded, **orphans))
        for key in orphans:
            self.assertNotIn(key, saved)
        self.assertEqual(store.load(), saved)

    def test_file_without_thinking_keys_loads_with_defaults(self):
        """A pre-thinking settings file loads with the new keys at
        their defaults (missing keys fall back through validation)."""
        thinking_keys = (
            "loopThinkingLevel", "chatThinkingLevel", "subagentThinkingLevel",
            "anthropicThinkingBudgetLow", "anthropicThinkingBudgetMedium",
            "anthropicThinkingBudgetHigh")
        store = loop_settings.SettingsStore(path=self.path)
        with open(self.path, "w", encoding="utf-8") as fh:
            json.dump({"maxSteps": 9}, fh)
        loaded = store.load()
        self.assertEqual(loaded["maxSteps"], 9)
        defaults = loop_settings.default_settings()
        for key in thinking_keys:
            self.assertEqual(loaded[key], defaults[key])

    def test_save_writes_valid_json(self):
        store = loop_settings.SettingsStore(path=self.path)
        store.save({"maxSteps": 7})
        with open(self.path, encoding="utf-8") as fh:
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

    def test_legacy_pipeline_keys_load_without_error(self):
        # settings.json files written by older versions may still carry
        # the removed review-pipeline keys; validation ignores unknown
        # keys, so the load must succeed and the keys must not surface
        # as live settings.
        with open(self.path, "w", encoding="utf-8") as fh:
            json.dump({"maxSteps": 9,
                       "reviewPipeline": [{"name": "x",
                                           "systemPrompt": "y"}],
                       "maxPipelineRounds": 2}, fh)
        store = loop_settings.SettingsStore(path=self.path)
        loaded = store.load()
        self.assertEqual(loaded["maxSteps"], 9)
        self.assertNotIn("reviewPipeline", loaded)
        self.assertEqual(loaded, loop_settings.validate_settings({"maxSteps": 9}))

    def test_save_creates_missing_directories(self):
        nested = os.path.join(self.tmp.name, "sub", "dir", "settings.json")
        store = loop_settings.SettingsStore(path=nested)
        store.save({"maxSteps": 5})
        self.assertTrue(os.path.isfile(nested))
        self.assertEqual(store.load()["maxSteps"], 5)


if __name__ == "__main__":
    unittest.main()
