#!/usr/bin/env python3
"""Code-tools settings tests.

Verifies the eight ``code*`` settings exist in all three channels with
the correct types and defaults, that the ``Settings`` dataclass has
matching fields, and that the CLI flags/env vars parse correctly.

Run with:  python -m unittest ralphman.tests.test_code_tools_settings -v
"""

import contextlib
import io
import os
import sys
import unittest
from dataclasses import fields
from unittest import mock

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


class CodeToolsCliTest(unittest.TestCase):
    """The CLI flags and env vars parse correctly."""

    def _parse(self, argv, env=None):
        from ralph import cli
        saved = {k: os.environ.get(k)
                 for k in (spec[2] for spec in CODE_SETTINGS.values())}
        try:
            for key, value in (env or {}).items():
                os.environ[key] = value
            with mock.patch.object(sys, "argv", ["ralph.py"] + argv):
                return cli.parse_args()
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value

    def test_defaults(self):
        args = self._parse([])
        self.assertTrue(args.code_tools_enabled)
        self.assertEqual(args.code_tools_max_file_size, 1_000_000)
        self.assertEqual(args.code_outline_max_entries, 50)
        self.assertEqual(args.code_search_def_max_results, 20)
        self.assertEqual(args.code_search_def_max_bytes, 102_400)
        self.assertEqual(args.code_search_node_max_results, 20)
        self.assertFalse(args.code_tools_dry_run_default)
        self.assertEqual(args.code_edit_node_max_replacements, 50)

    def test_flags_override_defaults(self):
        args = self._parse([
            "--code-tools-enabled", "false",
            "--code-tools-max-file-size", "4096",
            "--code-outline-max-entries", "10",
            "--code-search-def-max-results", "5",
            "--code-search-def-max-bytes", "2048",
            "--code-search-node-max-results", "7",
            "--code-tools-dry-run-default", "true",
            "--code-edit-node-max-replacements", "3",
        ])
        self.assertFalse(args.code_tools_enabled)
        self.assertEqual(args.code_tools_max_file_size, 4096)
        self.assertEqual(args.code_outline_max_entries, 10)
        self.assertEqual(args.code_search_def_max_results, 5)
        self.assertEqual(args.code_search_def_max_bytes, 2048)
        self.assertEqual(args.code_search_node_max_results, 7)
        self.assertTrue(args.code_tools_dry_run_default)
        self.assertEqual(args.code_edit_node_max_replacements, 3)

    def test_env_vars_override_defaults(self):
        args = self._parse([], env={
            "RALPH_CODE_TOOLS_ENABLED": "false",
            "RALPH_CODE_TOOLS_MAX_FILE_SIZE": "8192",
            "RALPH_CODE_OUTLINE_MAX_ENTRIES": "12",
            "RALPH_CODE_SEARCH_DEF_MAX_RESULTS": "4",
            "RALPH_CODE_SEARCH_DEF_MAX_BYTES": "4096",
            "RALPH_CODE_SEARCH_NODE_MAX_RESULTS": "6",
            "RALPH_CODE_TOOLS_DRY_RUN_DEFAULT": "true",
            "RALPH_CODE_EDIT_NODE_MAX_REPLACEMENTS": "9",
        })
        self.assertFalse(args.code_tools_enabled)
        self.assertEqual(args.code_tools_max_file_size, 8192)
        self.assertEqual(args.code_outline_max_entries, 12)
        self.assertEqual(args.code_search_def_max_results, 4)
        self.assertEqual(args.code_search_def_max_bytes, 4096)
        self.assertEqual(args.code_search_node_max_results, 6)
        self.assertTrue(args.code_tools_dry_run_default)
        self.assertEqual(args.code_edit_node_max_replacements, 9)

    def test_out_of_range_values_are_rejected(self):
        cases = [
            (["--code-tools-max-file-size", "0"],
             "--code-tools-max-file-size"),
            (["--code-outline-max-entries", "0"],
             "--code-outline-max-entries"),
            (["--code-search-def-max-results", "0"],
             "--code-search-def-max-results"),
            (["--code-search-def-max-bytes", "499"],
             "--code-search-def-max-bytes"),
            (["--code-search-node-max-results", "0"],
             "--code-search-node-max-results"),
            (["--code-edit-node-max-replacements", "0"],
             "--code-edit-node-max-replacements"),
        ]
        for argv, flag in cases:
            with self.subTest(flag=flag):
                with self.assertRaises(SystemExit):
                    with contextlib.redirect_stderr(io.StringIO()):
                        self._parse(argv)


if __name__ == "__main__":
    unittest.main()
