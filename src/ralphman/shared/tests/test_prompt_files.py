"""Tests for shared/prompt_files.py and the prompt-file settings keys."""

import os
import sys
import tempfile
import unittest
from pathlib import Path

# Allow running this module directly (`python shared/tests/test_prompt_files.py`)
# as well as via discovery from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import ralphman.settings as settings_module
from shared.prompt_files import TRUNCATION_MARKER, guidance_sections


class GuidanceSectionsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(
            self.tmp, ignore_errors=True))

    def _write(self, rel_path, content):
        full = os.path.join(self.tmp, rel_path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as fh:
            fh.write(content)
        return full

    def test_missing_files_are_skipped(self):
        self._write("AGENTS.md", "rules")
        sections = guidance_sections(self.tmp, ["AGENTS.md", "NOPE.md"])
        self.assertEqual([h for h, _ in sections], ["AGENTS.md"])

    def test_empty_list_gives_no_sections(self):
        self.assertEqual(guidance_sections(self.tmp, []), [])

    def test_absolute_paths_are_rejected(self):
        outside = os.path.join(tempfile.mkdtemp(), "secret.md")
        with open(outside, "w", encoding="utf-8") as fh:
            fh.write("secret")
        self.addCleanup(lambda: os.remove(outside))
        sections = guidance_sections(self.tmp, [outside])
        self.assertEqual(sections, [])

    def test_traversal_paths_are_rejected(self):
        for bad in ("../secret.md", "a/../../secret.md", "..\\secret.md",
                    "a/../b.md"):
            with self.subTest(path=bad):
                self.assertEqual(guidance_sections(self.tmp, [bad]), [])

    def test_truncation_marker_applied(self):
        self._write("AGENTS.md", "x" * 100)
        sections = guidance_sections(self.tmp, ["AGENTS.md"], per_file_cap=40)
        self.assertEqual(len(sections), 1)
        header, content = sections[0]
        self.assertEqual(header, "AGENTS.md")
        self.assertEqual(content, "x" * 40 + TRUNCATION_MARKER)

    def test_no_truncation_when_within_cap(self):
        self._write("AGENTS.md", "x" * 40)
        sections = guidance_sections(self.tmp, ["AGENTS.md"], per_file_cap=40)
        self.assertEqual(sections[0][1], "x" * 40)

    def test_order_is_preserved(self):
        self._write("b.md", "B")
        self._write("a.md", "A")
        self._write("c.md", "C")
        sections = guidance_sections(self.tmp, ["c.md", "a.md", "b.md"])
        self.assertEqual([h for h, _ in sections], ["c.md", "a.md", "b.md"])

    def test_default_cap_is_8000(self):
        self._write("AGENTS.md", "y" * 20000)
        sections = guidance_sections(self.tmp, ["AGENTS.md"])
        self.assertEqual(len(sections[0][1]), 8000 + len(TRUNCATION_MARKER))


class PromptFilesSettingsTests(unittest.TestCase):
    def test_defaults(self):
        defaults = settings_module.default_settings()
        self.assertEqual(defaults["promptFiles"], ["AGENTS.md"])
        self.assertEqual(defaults["promptFileLimit"], 8000)
        self.assertIn("project conventions", defaults["projectGuidanceHint"])

    def test_defaults_are_not_shared_between_calls(self):
        first = settings_module.default_settings()
        first["promptFiles"].append("EXTRA.md")
        second = settings_module.default_settings()
        self.assertEqual(second["promptFiles"], ["AGENTS.md"])

    def test_prompt_file_limit_must_be_int_and_at_least_1000(self):
        for bad in ("8000", True, 1.5):
            with self.assertRaises(ValueError):
                settings_module.validate_settings({"promptFileLimit": bad})
        with self.assertRaises(ValueError):
            settings_module.validate_settings({"promptFileLimit": 999})
        ok = settings_module.validate_settings({"promptFileLimit": 1000})
        self.assertEqual(ok["promptFileLimit"], 1000)

    def test_prompt_files_must_be_a_list_of_non_empty_strings(self):
        for bad in ("AGENTS.md", {}, 5):
            with self.assertRaises(ValueError):
                settings_module.validate_settings({"promptFiles": bad})
        for bad in ([""], ["  "], [5], [None]):
            with self.assertRaises(ValueError):
                settings_module.validate_settings({"promptFiles": bad})

    def test_prompt_files_reject_absolute_and_traversal_paths(self):
        for bad in (["/etc/passwd"], ["C:\\secrets.md"], ["../x.md"],
                    ["a/../../x.md"], ["..\\x.md"]):
            with self.subTest(value=bad):
                with self.assertRaises(ValueError):
                    settings_module.validate_settings({"promptFiles": bad})

    def test_prompt_files_empty_list_is_allowed(self):
        ok = settings_module.validate_settings({"promptFiles": []})
        self.assertEqual(ok["promptFiles"], [])

    def test_prompt_files_entries_are_stripped(self):
        ok = settings_module.validate_settings(
            {"promptFiles": [" AGENTS.md ", "docs/GUIDE.md"]})
        self.assertEqual(ok["promptFiles"], ["AGENTS.md", "docs/GUIDE.md"])

    def test_project_guidance_hint_must_be_a_string(self):
        for bad in (5, True, ["x"]):
            with self.assertRaises(ValueError):
                settings_module.validate_settings(
                    {"projectGuidanceHint": bad})
        ok = settings_module.validate_settings(
            {"projectGuidanceHint": "  custom hint  "})
        self.assertEqual(ok["projectGuidanceHint"], "custom hint")

    def test_roundtrip_through_store(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(
            tmp, ignore_errors=True))
        store = settings_module.SettingsStore(
            path=os.path.join(tmp, "settings.json"))
        saved = store.save({"promptFiles": ["A.md", "b.md"],
                            "promptFileLimit": 2000,
                            "projectGuidanceHint": "hint"})
        self.assertEqual(saved["promptFiles"], ["A.md", "b.md"])
        loaded = store.load()
        self.assertEqual(loaded["promptFiles"], ["A.md", "b.md"])
        self.assertEqual(loaded["promptFileLimit"], 2000)
        self.assertEqual(loaded["projectGuidanceHint"], "hint")


if __name__ == "__main__":
    unittest.main()
