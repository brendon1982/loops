#!/usr/bin/env python3
"""The chat system prompt's section recipe.

``build_chat_messages`` accumulates its system prompt as a list of
named sections (``compose_system_prompt`` -> ``PromptComposer``); the
render wraps every section's text in its ``<name>`` tags and joins those
with ``"\\n\\n"``, which must reproduce the composed system message
content byte-identically. These tests pin that contract with default and
custom settings, with the board-tool registry (the conditional
sections), and that injected file content lands verbatim inside its
section's tags.

Run with:  python -m unittest ralphman.tests.chat_engine.test_chat_engine_sections -v
"""

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Per-module guards (network + chat-store flush), installed below.
from ralphman.shared import chat_store_guard, network_guard  # noqa: E402


def setUpModule():
    """Install both per-module guards (network + chat-store flush)."""
    network_guard.setUpModule()
    chat_store_guard.setUpModule()


def tearDownModule():
    """Uninstall both per-module guards; the store guard reports leaks."""
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()

import ralphman.chat_engine  # noqa: E402
chat_engine = ralphman.chat_engine  # noqa: F811
from tools.chat_support.chat_registry import TOOLS as CHAT_TOOL_SPECS  # noqa: E402
from ralphman.shared.prompt_composer import wrap_section  # noqa: E402


def wrapped(sections) -> str:
    """The recipe reconstructed the way the composer renders it."""
    return "\n\n".join(wrap_section(section.name, section.text)
                       for section in sections)

_NONBOARD_SPECS = [
    {"function": {"name": "run_command"}},
    {"function": {"name": "read_file"}},
]
_BOARD_SPEC = {"function": {"name": "goal_list"}}


class ChatSectionRecipeTest(unittest.TestCase):
    """The tag-wrapped sections reproduce the system message exactly."""

    def setUp(self):
        self._tmp = tempfile.mkdtemp(prefix="ralphman-chat-sections-")

    def tearDown(self):
        shutil.rmtree(self._tmp, ignore_errors=True)

    def _build(self, settings=None, **kwargs):
        return chat_engine.build_chat_messages(
            [], settings=settings, collect_sections=True, **kwargs)

    def test_defaults_join_to_the_system_content(self):
        # Plain defaults: no tool specs, no custom settings.
        messages, sections = self._build()
        joined = wrapped(sections)
        self.assertEqual(joined, messages[0]["content"])

    def test_every_section_renders_inside_its_tags(self):
        messages, sections = self._build()
        content = messages[0]["content"]
        for section in sections:
            self.assertIn("<%s>\n" % section.name, content)
            self.assertIn("\n</%s>" % section.name, content)

    def test_section_names_and_conditions_in_append_order(self):
        messages, sections = self._build()
        # The classifier/plain path carries the unconditional sections
        # only; the conditional ones are gated on tool specs/settings.
        self.assertEqual(
            [section.name for section in sections],
            ["base", "compact_tool_note", "bulk_kill_note",
             "workspace_note"])
        self.assertTrue(all(section.condition for section in sections))
        self.assertTrue(all(section.provenance for section in sections))

    def test_board_registry_sections_come_in_append_order(self):
        messages, sections = self._build(
            tool_specs=[_NONBOARD_SPECS[0], _BOARD_SPEC])
        names = [section.name for section in sections]
        self.assertEqual(
            names,
            ["base", "compact_tool_note", "bulk_kill_note",
             "workspace_note", "tool_precedence_nudge",
             "board_guidance_note", "skills_listing"])
        joined = wrapped(sections)
        self.assertEqual(joined, messages[0]["content"])

    def test_custom_settings_and_context_join_byte_identically(self):
        # Custom base prompt, a chat-context line, and a guidance file.
        (open(os.path.join(self._tmp, "AGENTS.md"), "w",
              encoding="utf-8")).write("GUIDANCE SENTINEL TEXT\n")
        settings = {
            "chatSystemPrompt": "CUSTOM BASE PROMPT MARKER",
            "promptFiles": ["AGENTS.md"],
            "projectGuidanceHint": "FOLLOW THE CONVENTIONS.",
        }
        messages, sections = self._build(
            settings=settings, workspace=self._tmp,
            chat_context='Current chat: "Test" (id: abc)')
        names = [section.name for section in sections]
        self.assertEqual(names[-2:], ["project_guidance", "chat_context"])
        joined = wrapped(sections)
        self.assertEqual(joined, messages[0]["content"])
        self.assertIn("GUIDANCE SENTINEL TEXT", joined)
        # The injected file body passes through verbatim between the
        # section's tags - the boundary, not the content, is markup.
        guidance = next(s for s in sections
                        if s.name == "project_guidance")
        self.assertEqual(
            wrap_section("project_guidance", guidance.text),
            "<project_guidance>\n%s\n</project_guidance>" % guidance.text)
        self.assertIn("<project_guidance>\n## Project guidance",
                      messages[0]["content"])
        # The trailing chat-context line is a separate tagged section,
        # not part of the guidance block.
        self.assertLess(
            messages[0]["content"].index("</project_guidance>"),
            messages[0]["content"].index("<chat_context>"))

    def test_each_mode_variant_selects_its_compact_note(self):
        for mode, note in (
                ("strip", chat_engine.COMPACT_TOOL_NOTE),
                ("placeholder", chat_engine.COMPACT_TOOL_NOTE_PLACEHOLDER),
                ("truncate", chat_engine.COMPACT_TOOL_NOTE_TRUNCATE)):
            with self.subTest(mode=mode):
                messages, sections = self._build(compact_mode=mode)
                by_name = {s.name: s for s in sections}
                self.assertEqual(by_name["compact_tool_note"].text, note)
                joined = wrapped(sections)
                self.assertEqual(joined, messages[0]["content"])

    def test_plain_return_unchanged_with_collect_sections_off(self):
        # Existing callers: the plain list return is untouched.
        messages = chat_engine.build_chat_messages([])
        self.assertIsInstance(messages, list)
        self.assertEqual(messages[0]["role"], "system")


if __name__ == "__main__":
    unittest.main()
