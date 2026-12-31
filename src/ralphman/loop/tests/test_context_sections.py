#!/usr/bin/env python3
"""The loop system prompt's section recipe.

``build_system_prompt`` accumulates its prompt as a list of named
sections (``PromptComposer``); the render wraps every section's text in
its ``<name>`` tags and joins those with ``"\\n\\n"``, which must
reproduce the composed prompt byte-identically. These tests pin that
contract with defaults and with the conditional sections (worktree
clause, guidance, comments) in play, and that injected file content
lands verbatim inside its section's tags.

Run with:  python -m unittest ralphman.loop.tests.test_context_sections -v
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "..", ".."))

from shared import network_guard  # noqa: E402


def setUpModule():
    """Install the per-module network guard."""
    network_guard.setUpModule()


def tearDownModule():
    """Uninstall the per-module network guard."""
    network_guard.tearDownModule()

from ralphman.loop.context import build_system_prompt  # noqa: E402

GOAL = "Goal: do the thing."


def wrapped(sections) -> str:
    """The recipe reconstructed the way the composer renders it."""
    from shared.prompt_composer import wrap_section
    return "\n\n".join(wrap_section(section.name, section.text)
                       for section in sections)


class LoopSectionRecipeTest(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-loop-sections-")
        self.workspace = Path(self.tmpdir)
        (self.workspace / "GOAL.md").write_text(GOAL, encoding="utf-8")
        (self.workspace / "PROGRESS.md").write_text(
            "(PROGRESS.md is missing or empty)\n", encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def build(self, **overrides):
        kwargs = dict(
            workspace=self.workspace,
            goal_path=self.workspace / "GOAL.md",
            progress_path=self.workspace / "PROGRESS.md",
            goal_override=GOAL,
            instructions="BASE INSTRUCTIONS MARKER",
        )
        kwargs.update(overrides)
        return build_system_prompt(**kwargs)

    def test_defaults_join_byte_identically(self):
        prompt, sections = self.build(collect_sections=True)
        joined = wrapped(sections)
        self.assertEqual(joined, prompt)
        self.assertEqual(self.build(), prompt)

    def test_every_section_renders_inside_its_tags(self):
        prompt, sections = self.build(collect_sections=True)
        for section in sections:
            self.assertIn("<%s>\n" % section.name, prompt)
            self.assertIn("\n</%s>" % section.name, prompt)

    def test_guidance_file_content_sits_inside_the_guidance_tags(self):
        # The injected file body keeps its own ``#`` headings verbatim
        # between the per-file tags, and the tag boundaries tell the
        # model where our structure ends and the file's content begins
        # (both at the section level and around each file).
        (self.workspace / "AGENTS.md").write_text(
            "# Conventions\n\nAGENTS SENTINEL BODY\n",
            encoding="utf-8")
        prompt, sections = self.build(
            collect_sections=True, prompt_files=["AGENTS.md"])
        guidance = next(s for s in sections
                        if s.name == "project_guidance")
        self.assertEqual(
            wrapped([guidance]),
            "<project_guidance>\n%s\n</project_guidance>" % guidance.text)
        self.assertIn("<project_guidance>\n## Project guidance", prompt)
        self.assertIn('<AGENTS_md name="AGENTS.md">\n# Conventions', prompt)
        self.assertIn("AGENTS SENTINEL BODY\n</AGENTS_md>\n</project_guidance>",
                      prompt)
        self.assertIn("# Conventions", prompt)
        # The run-context block is structural, not file content: it
        # follows the guidance section instead of hiding inside it.
        self.assertLess(prompt.index("</project_guidance>"),
                        prompt.index("# Run context"))

    def test_section_names_and_conditions_in_append_order(self):
        prompt, sections = self.build(collect_sections=True)
        names = [section.name for section in sections]
        self.assertEqual(
            names,
            ["base", "workspace_note", "tool_precedence_nudge",
             "compact_tool_note", "run_context"])
        self.assertTrue(all(section.condition for section in sections))
        self.assertTrue(all(section.provenance for section in sections))

    def test_conditional_sections_join_byte_identically(self):
        # Worktree clause, guidance section, and comments all present.
        (self.workspace / "AGENTS.md").write_text(
            "GUIDANCE SENTINEL TEXT\n", encoding="utf-8")
        prompt, sections = self.build(
            collect_sections=True,
            worktree=True,
            prompt_files=["AGENTS.md"],
            project_guidance_hint="FOLLOW THE CONVENTIONS.",
            comments=[{"text": "steer here", "created": 1.0}],
        )
        names = [section.name for section in sections]
        self.assertEqual(
            names,
            ["base", "workspace_note", "worktree_note",
             "tool_precedence_nudge", "compact_tool_note",
             "project_guidance", "run_context", "user_comments"])
        joined = wrapped(sections)
        self.assertEqual(joined, prompt)
        self.assertIn("GUIDANCE SENTINEL TEXT", joined)
        self.assertIn("steer here", joined)

    def test_default_instructions_base_section(self):
        # With no instructions the base section is the DEFAULT_PROMPT.
        from shared.prompts import DEFAULT_PROMPT
        _prompt, sections = self.build(instructions=None,
                                       collect_sections=True)
        self.assertEqual(sections[0].name, "base")
        # The composed base section is the DEFAULT_PROMPT, stripped
        # (the builder's existing base handling, unchanged).
        self.assertEqual(sections[0].text, DEFAULT_PROMPT.strip())

    def test_plain_return_unchanged_with_collect_sections_off(self):
        # Existing callers keep the plain string return.
        self.assertIsInstance(self.build(), str)


if __name__ == "__main__":
    unittest.main()
