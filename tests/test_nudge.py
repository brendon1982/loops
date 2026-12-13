"""Tests for the tool-precedence nudge generator (``tools/nudge.py``).

The generator is pure data: it takes the tool names present in a
registry and renders the three-section precedence block. These tests
cover the full tool list, the read-only review list, section omission,
the empty/irrelevant cases, and the languages_text variants.

Run with:  python -m unittest tests.test_nudge -v
"""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.nudge import tool_precedence_nudge  # noqa: E402

#: The full loop/chat tool set (the names the loop registry offers).
FULL_TOOLS = [
    "run_command", "read_file", "write_file", "edit_file", "search_file",
    "code_outline", "code_symbol_at", "code_search_def", "code_search_node",
    "code_edit_node", "code_wrap_node",
]

#: The read-only review registry's tool set.
READONLY_TOOLS = [
    "run_command", "read_file", "search_file",
    "code_outline", "code_symbol_at", "code_search_def", "code_search_node",
]


class FullListTest(unittest.TestCase):
    def test_full_list_has_three_numbered_sections(self):
        block = tool_precedence_nudge(FULL_TOOLS, "Python, JavaScript, Go")
        self.assertIn("Tool precedence", block)
        self.assertIn("1. Code tools", block)
        self.assertIn("2. File tools", block)
        self.assertIn("3. run_command", block)

    def test_full_list_names_every_tool(self):
        block = tool_precedence_nudge(FULL_TOOLS, "Python, JavaScript, Go")
        for name in FULL_TOOLS:
            self.assertIn(name, block)

    def test_languages_text_appears_in_code_section_header(self):
        block = tool_precedence_nudge(FULL_TOOLS, "Python, JavaScript, Go")
        self.assertIn("(Tree-sitter; supports Python, JavaScript, Go)",
                      block)

    def test_empty_languages_text_omits_language_list(self):
        block = tool_precedence_nudge(FULL_TOOLS, "")
        self.assertIn("1. Code tools (Tree-sitter)", block)
        self.assertNotIn("supports", block)

    def test_run_command_section_is_last_resort_wording(self):
        block = tool_precedence_nudge(FULL_TOOLS)
        self.assertIn("last resort for file work", block)


class ReadonlyListTest(unittest.TestCase):
    def test_readonly_list_omits_write_tools(self):
        block = tool_precedence_nudge(READONLY_TOOLS)
        self.assertNotIn("code_edit_node", block)
        self.assertNotIn("code_wrap_node", block)
        self.assertNotIn("write_file", block)
        self.assertNotIn("edit_file", block)

    def test_readonly_file_section_lists_only_read_and_search(self):
        block = tool_precedence_nudge(READONLY_TOOLS)
        self.assertIn("- read_file:", block)
        self.assertIn("- search_file:", block)
        # Section 2 is present but carries only the two read-only tools.
        self.assertIn("2. File tools", block)

    def test_readonly_code_section_lists_only_readonly_code_tools(self):
        block = tool_precedence_nudge(READONLY_TOOLS)
        for name in ("code_outline", "code_symbol_at", "code_search_def",
                     "code_search_node"):
            self.assertIn(name, block)


class SectionOmissionTest(unittest.TestCase):
    def test_no_code_tools_omits_section_one(self):
        block = tool_precedence_nudge(
            ["read_file", "write_file", "edit_file", "search_file",
             "run_command"])
        self.assertNotIn("Code tools", block)
        # File tools become section 1, run_command section 2.
        self.assertIn("1. File tools", block)
        self.assertIn("2. run_command", block)

    def test_no_file_tools_omits_section_two(self):
        block = tool_precedence_nudge(
            ["code_outline", "code_symbol_at", "run_command"])
        self.assertNotIn("File tools", block)
        self.assertIn("1. Code tools", block)
        self.assertIn("2. run_command", block)

    def test_only_run_command_is_a_single_section(self):
        block = tool_precedence_nudge(["run_command"])
        self.assertNotIn("Code tools", block)
        self.assertNotIn("File tools", block)
        self.assertIn("1. run_command", block)


class EmptyAndIrrelevantTest(unittest.TestCase):
    def test_empty_list_returns_empty_string(self):
        self.assertEqual(tool_precedence_nudge([]), "")

    def test_none_list_returns_empty_string(self):
        self.assertEqual(tool_precedence_nudge(None), "")

    def test_unrelated_tools_return_empty_string(self):
        # Board/goal tools are not part of the precedence block; a list
        # of only those yields nothing.
        self.assertEqual(
            tool_precedence_nudge(["goal_list", "board_query",
                                   "chat_rename", "compact"]), "")


class UnknownToolTest(unittest.TestCase):
    def test_names_outside_every_category_are_never_mentioned(self):
        # The nudge must not reference tools that aren't in the
        # registry's known categories: an unrelated name never renders.
        block = tool_precedence_nudge(["read_file", "goal_list"])
        self.assertNotIn("goal_list", block)


if __name__ == "__main__":
    unittest.main()