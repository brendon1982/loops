#!/usr/bin/env python3
"""Instance-suffix and settings-path tests for the RalphMan settings
module.

Split out of the former ``ralphman/tests/test_settings.py``.

Run with:  python -m unittest ralphman.tests.settings.test_settings_paths -v
"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))
sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..", "migrations"))

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import ralphman.settings as loop_settings  # noqa: E402
settings = loop_settings  # noqa: F811  # noqa: E402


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
