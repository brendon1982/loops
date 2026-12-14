#!/usr/bin/env python3
"""Persistence tests for the RalphMan settings module (SettingsStore).

Split out of the former ``ralphman/tests/test_settings.py``.

Run with:  python -m unittest ralphman.tests.test_settings_persistence -v
"""

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "migrations"))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import settings as loop_settings  # noqa: E402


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

    def test_compact_at_percent_roundtrip(self):
        """compactAtPercent survives a save/load round-trip."""
        store = loop_settings.SettingsStore(path=self.path)
        saved = store.save({"compactAtPercent": 65})
        self.assertEqual(saved["compactAtPercent"], 65)
        self.assertEqual(store.load()["compactAtPercent"], 65)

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


if __name__ == "__main__":
    unittest.main()
