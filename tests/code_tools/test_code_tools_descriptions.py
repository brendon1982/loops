"""Tests for the dynamically-composed code tool descriptions.

The code tools build their descriptions at import time from the
language plugin registry (``PLUGINS``), so the descriptions stay in
sync with the registered languages. These tests assert that no tool
description hardcodes a language-restrictive claim and that the
language-specific descriptions mention every registered language.
"""

import unittest

from tools.code_tools import (
    code_edit_node,
    code_search_def,
    code_search_node,
    code_outline,
    code_symbol_at,
    code_wrap_node,
)
from tools.code.descriptions import (
    decorator_support_text,
    except_clause_text,
    supported_languages_text,
    try_except_idiom_text,
)
from tools.code.languages import PLUGINS

TOOL_MODULES = (
    code_outline,
    code_symbol_at,
    code_search_def,
    code_search_node,
    code_edit_node,
    code_wrap_node,
)


def _description(module) -> str:
    return module.TOOL_SPEC["function"]["description"]


class TestDescriptionLanguageList(unittest.TestCase):
    def test_registry_has_five_languages(self):
        self.assertEqual(
            supported_languages_text(),
            "Python, JavaScript, Go, Rust, C#",
        )

    def test_search_tools_list_all_languages(self):
        # The tools that search source files must name every registered
        # language, not just Python.
        for module in (code_search_def, code_search_node):
            desc = _description(module)
            for plugin in PLUGINS.values():
                self.assertIn(
                    plugin.name, desc,
                    f"{module.TOOL_NAME} description omits "
                    f"{plugin.name}",
                )

    def test_outline_lists_all_languages(self):
        desc = _description(code_outline)
        for plugin in PLUGINS.values():
            self.assertIn(plugin.name, desc)

    def test_no_description_says_python_files(self):
        # No tool description may claim to search/outline "Python
        # files" -- that is language-restrictive and wrong now that
        # the registry covers multiple languages.
        for module in TOOL_MODULES:
            desc = _description(module)
            self.assertNotIn("Python files", desc)
            self.assertNotIn("Python file:", desc)
            self.assertNotIn("of a Python file", desc)

    def test_symbol_at_description_is_language_neutral(self):
        desc = _description(code_symbol_at)
        self.assertNotIn("Python", desc)
        self.assertIn("auto-detected from the extension", desc)

    def test_edit_node_description_is_language_neutral(self):
        desc = _description(code_edit_node)
        self.assertNotIn("Python", desc)


class TestWrapNodeDescription(unittest.TestCase):
    def test_mentions_all_language_idioms(self):
        desc = _description(code_wrap_node)
        for plugin in PLUGINS.values():
            self.assertIn(plugin.try_except_label(), desc)
            self.assertIn(plugin.name, desc)

    def test_idiom_text_matches_plugins(self):
        self.assertEqual(
            try_except_idiom_text(),
            "try/except for Python, try/catch for JavaScript, "
            "defer/recover for Go, no try/catch for Rust, "
            "try/catch for C#",
        )

    def test_except_clause_text_covers_every_language(self):
        text = except_clause_text()
        for plugin in PLUGINS.values():
            self.assertIn(plugin.except_clause_description(), text)

    def test_decorator_support_is_dynamic(self):
        self.assertEqual(
            decorator_support_text(), "supported for Python and C#"
        )
        self.assertIn("supported for Python and C#",
                      _description(code_wrap_node))


class TestDescriptionFragments(unittest.TestCase):
    def test_supported_languages_text_follows_registry_order(self):
        expected = ", ".join(
            dict.fromkeys(p.name for p in PLUGINS.values())
        )
        self.assertEqual(supported_languages_text(), expected)


if __name__ == "__main__":
    unittest.main()
