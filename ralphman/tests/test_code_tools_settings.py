#!/usr/bin/env python3
"""Code-tools settings tests.

Verifies the eight ``code*`` settings exist in the settings defaults
with the correct types and values, that the ``Settings`` dataclass has
matching fields, and that the settings validation rules accept/reject
the right values.

Run with:  python -m unittest ralphman.tests.test_code_tools_settings -v
"""

import os
import sys
import unittest
from dataclasses import fields

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "migrations"))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import settings as loop_settings  # noqa: E402
from ralphman.loop.settings import Settings  # noqa: E402

#: settings key -> (Settings field, CLI flag, env var, default).
CODE_SETTINGS = {
    "codeToolsEnabled": ("code_tools_enabled", "--code-tools-enabled",
                         "RALPH_CODE_TOOLS_ENABLED", True),
    "codeToolsMaxFileSize": ("code_tools_max_file_size",
                             "--code-tools-max-file-size",
                             "RALPH_CODE_TOOLS_MAX_FILE_SIZE", 1_000_000),
    "codeOutlineMaxEntries": ("code_outline_max_entries",
                              "--code-outline-max-entries",
                              "RALPH_CODE_OUTLINE_MAX_ENTRIES", 50),
    "codeSearchDefMaxResults": ("code_search_def_max_results",
                              "--code-search-def-max-results",
                              "RALPH_CODE_SEARCH_DEF_MAX_RESULTS", 20),
    "codeSearchDefMaxBytes": ("code_search_def_max_bytes",
                            "--code-search-def-max-bytes",
                            "RALPH_CODE_SEARCH_DEF_MAX_BYTES", 102_400),
    "codeSearchNodeMaxResults": ("code_search_node_max_results",
                               "--code-search-node-max-results",
                               "RALPH_CODE_SEARCH_NODE_MAX_RESULTS", 20),
    "codeToolsDryRunDefault": ("code_tools_dry_run_default",
                               "--code-tools-dry-run-default",
                               "RALPH_CODE_TOOLS_DRY_RUN_DEFAULT", False),
    "codeEditNodeMaxReplacements": ("code_edit_node_max_replacements",
                                    "--code-edit-node-max-replacements",
                                    "RALPH_CODE_EDIT_NODE_MAX_REPLACEMENTS",
                                    50),
}

#: The six integer settings and their minimum accepted values.
_INT_RULES = {
    "codeToolsMaxFileSize": 1,
    "codeOutlineMaxEntries": 1,
    "codeSearchDefMaxResults": 1,
    "codeSearchDefMaxBytes": 500,
    "codeSearchNodeMaxResults": 1,
    "codeEditNodeMaxReplacements": 1,
}


class CodeToolsDefaultsTest(unittest.TestCase):
    def test_defaults_have_correct_types_and_values(self):
        defaults = loop_settings.default_settings()
        for key, (_field, _flag, _env, expected) in CODE_SETTINGS.items():
            with self.subTest(key=key):
                self.assertIn(key, defaults)
                self.assertEqual(defaults[key], expected)
                if isinstance(expected, bool):
                    self.assertIsInstance(defaults[key], bool)
                else:
                    self.assertIsInstance(defaults[key], int)
                    self.assertNotIsInstance(defaults[key], bool)

    def test_settings_dataclass_has_matching_fields(self):
        field_names = {f.name for f in fields(Settings)}
        for key, (field, _flag, _env, expected) in CODE_SETTINGS.items():
            with self.subTest(key=key):
                self.assertIn(field, field_names)
                self.assertEqual(getattr(Settings(), field), expected)


class CodeToolsValidationTest(unittest.TestCase):
    def test_int_fields_must_be_integers(self):
        for key in _INT_RULES:
            with self.subTest(key=key):
                with self.assertRaises(ValueError):
                    loop_settings.validate_settings({key: "not-an-int"})
                with self.assertRaises(ValueError):
                    loop_settings.validate_settings({key: True})

    def test_bool_fields_must_be_bools(self):
        for key in ("codeToolsEnabled", "codeToolsDryRunDefault"):
            with self.subTest(key=key):
                with self.assertRaises(ValueError):
                    loop_settings.validate_settings({key: "yes"})

    def test_range_checks(self):
        for key, minimum in _INT_RULES.items():
            with self.subTest(key=key):
                with self.assertRaises(ValueError):
                    loop_settings.validate_settings({key: minimum - 1})

    def test_valid_values_pass_through(self):
        data = {key: minimum for key, minimum in _INT_RULES.items()}
        data["codeToolsEnabled"] = False
        data["codeToolsDryRunDefault"] = True
        result = loop_settings.validate_settings(data)
        for key in _INT_RULES:
            self.assertEqual(result[key], _INT_RULES[key])
        self.assertFalse(result["codeToolsEnabled"])
        self.assertTrue(result["codeToolsDryRunDefault"])



if __name__ == "__main__":
    unittest.main()
