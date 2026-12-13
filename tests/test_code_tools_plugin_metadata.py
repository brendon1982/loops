"""Tests for language plugin metadata: ``name``,
``supported_languages_text()``, and ``except_clause_description()``.

Pure metadata additions: these tests assert the display strings the
code tools will use in dynamically-rendered descriptions.
"""

import unittest
from pathlib import Path

from tools.code.languages import (
    GO,
    JAVASCRIPT,
    PLUGINS,
    PYTHON,
    supported_languages_text,
)
from tools.code.languages.workspace import WorkspaceLanguageRegistry


class PluginNameTest(unittest.TestCase):
    def test_python_name(self):
        self.assertEqual(PYTHON.name, "Python")

    def test_javascript_name(self):
        self.assertEqual(JAVASCRIPT.name, "JavaScript")

    def test_go_name(self):
        self.assertEqual(GO.name, "Go")

    def test_every_registered_plugin_has_a_name(self):
        for plugin in PLUGINS.values():
            self.assertIsInstance(plugin.name, str)
            self.assertTrue(plugin.name.strip())


class SupportedLanguagesTextTest(unittest.TestCase):
    def test_returns_all_registered_names(self):
        expected = ", ".join(
            dict.fromkeys(p.name for p in PLUGINS.values())
        )
        self.assertEqual(supported_languages_text(), expected)

    def test_known_order(self):
        # PLUGINS is built from (PYTHON, JAVASCRIPT, GO) in that order.
        self.assertEqual(supported_languages_text(), "Python, JavaScript, Go")


class WorkspaceSupportedLanguagesTextTest(unittest.TestCase):
    def test_default_workspace_lists_all_languages(self):
        # Ordering follows supported_extensions() (sorted extensions).
        registry = WorkspaceLanguageRegistry(Path("."))
        self.assertEqual(
            registry.supported_languages_text(),
            "Go, JavaScript, Python",
        )

    def test_restricted_workspace_lists_subset(self):
        registry = WorkspaceLanguageRegistry(Path("."), [".py", ".go"])
        self.assertEqual(registry.supported_languages_text(), "Go, Python")

    def test_restricted_workspace_single_language(self):
        registry = WorkspaceLanguageRegistry(Path("."), ["js"])
        self.assertEqual(registry.supported_languages_text(), "JavaScript")


class ExceptClauseDescriptionTest(unittest.TestCase):
    def test_python_description(self):
        desc = PYTHON.except_clause_description()
        self.assertIsInstance(desc, str)
        self.assertTrue(desc.strip())
        self.assertIn("exception type", desc)
        self.assertIn("ValueError", desc)
        self.assertIn("Exception", desc)

    def test_javascript_description(self):
        desc = JAVASCRIPT.except_clause_description()
        self.assertIsInstance(desc, str)
        self.assertTrue(desc.strip())
        self.assertIn("catch parameter", desc)
        self.assertIn("'e'", desc)

    def test_go_description(self):
        desc = GO.except_clause_description()
        self.assertIsInstance(desc, str)
        self.assertTrue(desc.strip())
        self.assertIn("recovered value", desc)
        self.assertIn("'r'", desc)

    def test_descriptions_match_default_values(self):
        # Each description should mention the plugin's default value.
        for plugin in (PYTHON, JAVASCRIPT, GO):
            desc = plugin.except_clause_description()
            self.assertIn(plugin.default_except_clause(), desc)


if __name__ == "__main__":
    unittest.main()
