#!/usr/bin/env python3
"""The subagent system prompt's section recipe.

``build_subagent_prompt`` accumulates its prompt as a list of named
sections (``PromptComposer`` — the same seam the chat and loop builders
use); the render wraps every section's text in its ``<name>`` tags and
joins those with ``"\\n\\n"``, which must reproduce the composed prompt
byte-identically. These tests pin that contract with defaults and with
the conditional sections (brief context, guidance, skills listing) in
play, and that injected file content lands verbatim inside its tags.

Run with:  python -m unittest ralphman.tests.subagent.test_subagent_prompt_sections -v
"""

import os
import shutil
import sys
import tempfile
from pathlib import Path
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ralphman.shared import network_guard  # noqa: E402


def setUpModule():
    """Install the per-module network guard."""
    network_guard.setUpModule()


def tearDownModule():
    """Uninstall the per-module network guard."""
    network_guard.tearDownModule()

from ralphman.subagent.prompt import (  # noqa: E402
    COMPACT_GUIDANCE_NOTE,
    build_subagent_prompt,
)
from ralphman.subagent.settings import SubagentSettings  # noqa: E402
from ralphman.shared.prompt_composer import wrap_section  # noqa: E402

BRIEF = ("STANDINGS MARKER: keep the board tidy.\n\n"
         "## Task\n\nDo the actual thing.\n")


def wrapped(sections) -> str:
    """The recipe reconstructed the way the composer renders it."""
    return "\n\n".join(wrap_section(section.name, section.text)
                       for section in sections)


class SubagentSectionRecipeTest(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-subagent-sections-")

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_defaults_join_byte_identically(self):
        # No brief context, no guidance, no skills listing: the
        # standing sections lead on their own.
        prompt, sections = build_subagent_prompt(
            "## Task\n\nDo the thing.", collect_sections=True)
        names = [section.name for section in sections]
        self.assertEqual(
            names, ["subagent_intro", "compact_guidance_note"])
        self.assertTrue(all(section.condition for section in sections))
        self.assertTrue(all(section.provenance for section in sections))
        joined = wrapped(sections)
        self.assertEqual(joined, prompt)
        self.assertEqual(build_subagent_prompt("## Task\n\nDo the thing."),
                         prompt)

    def test_every_section_renders_inside_its_tags(self):
        prompt, sections = build_subagent_prompt(
            "## Task\n\nDo the thing.", collect_sections=True)
        for section in sections:
            self.assertIn("<%s>\n" % section.name, prompt)
            self.assertIn("\n</%s>" % section.name, prompt)

    def test_prompt_never_mentions_the_iteration_count(self):
        # The iteration line is gone: a subagent does not know (or
        # need) which iteration it is on, and a per-iteration-changing
        # line would break the identical system-prompt prefix.
        prompt = build_subagent_prompt(BRIEF)
        self.assertNotIn("Current iteration", prompt)
        _, sections = build_subagent_prompt(BRIEF, collect_sections=True)
        self.assertNotIn("iteration_line",
                         [section.name for section in sections])

    def test_stable_sections_lead_and_brief_context_trails(self):
        # Stable-first ordering: intro, guidance, skills listing before
        # the per-run brief context, so the identical leading prefix
        # (stable across runs in a workspace) can hit the inference
        # engine's implicit prefix cache.
        Path(self.tmpdir, "AGENTS.md").write_text(
            "GUIDANCE SENTINEL TEXT\n", encoding="utf-8")
        settings = SubagentSettings(prompt_files=["AGENTS.md"])
        prompt, sections = build_subagent_prompt(
            BRIEF, workspace=self.tmpdir, settings=settings,
            skills_listing="- skill-a: does things",
            collect_sections=True)
        names = [section.name for section in sections]
        self.assertEqual(
            names,
            ["subagent_intro", "compact_guidance_note",
             "project_guidance_hint",
             "guidance:AGENTS.md", "skills_listing", "brief_context"])
        joined = wrapped(sections)
        self.assertEqual(joined, prompt)
        self.assertIn("GUIDANCE SENTINEL TEXT", joined)
        self.assertIn("STANDINGS MARKER", joined)
        self.assertNotIn("Current iteration", prompt)
        # The guidance file's body passes through verbatim between its
        # own per-file tag (inside the section tag); the section name
        # keeps the file path verbatim as identity.
        by_name = {section.name: section.text for section in sections}
        self.assertIn("GUIDANCE SENTINEL TEXT",
                      by_name["guidance:AGENTS.md"])
        self.assertIn('<AGENTS_md name="AGENTS.md">',
                      by_name["guidance:AGENTS.md"])
        self.assertIn("</AGENTS_md>", by_name["guidance:AGENTS.md"])
        self.assertIn("<guidance:AGENTS.md>\n", prompt)
        self.assertIn("</guidance:AGENTS.md>", prompt)
        # The per-run brief context trails the workspace content.
        self.assertLess(prompt.index("</guidance:AGENTS.md>"),
                        prompt.index("<brief_context>"))

    def test_guidance_without_hint_skips_the_hint_section(self):
        Path(self.tmpdir, "AGENTS.md").write_text(
            "GUIDANCE SENTINEL TEXT\n", encoding="utf-8")
        settings = SubagentSettings(prompt_files=["AGENTS.md"],
                                    project_guidance_hint="")
        prompt, sections = build_subagent_prompt(
            BRIEF, workspace=self.tmpdir, settings=settings,
            collect_sections=True)
        names = [section.name for section in sections]
        self.assertNotIn("project_guidance_hint", names)
        self.assertEqual(
            names,
            ["subagent_intro", "compact_guidance_note",
             "guidance:AGENTS.md", "brief_context"])
        joined = wrapped(sections)
        self.assertEqual(joined, prompt)

    def test_plain_return_unchanged_with_collect_sections_off(self):
        # Existing callers keep the plain string return.
        self.assertIsInstance(build_subagent_prompt(BRIEF), str)


class SubagentCompactGuidanceTest(unittest.TestCase):
    """The compaction-guidance note rides every run.

    The model must know the compact tool exists as a survival tool
    regardless of what the brief says, so the note is an unconditional
    named section (the loop's ``compact_tool_note`` append pattern):
    present under its name in a default build and in a section list,
    and worded for the subagent's store-backed compaction.
    """

    def test_present_in_default_build_and_under_its_name(self):
        prompt, sections = build_subagent_prompt(
            "## Task\n\nDo the thing.", collect_sections=True)
        by_name = {section.name: section for section in sections}
        self.assertIn("compact_guidance_note", by_name)
        self.assertIn(COMPACT_GUIDANCE_NOTE, prompt)
        self.assertEqual(by_name["compact_guidance_note"].text,
                         COMPACT_GUIDANCE_NOTE)

    def test_present_with_a_guidance_files_workspace_build(self):
        # The note is appended before the guidance sections, so every
        # build shape carries it (stable-leading ordering).
        tmpdir = tempfile.mkdtemp(prefix="ralphman-subagent-compact-")
        try:
            Path(tmpdir, "AGENTS.md").write_text(
                "GUIDANCE SENTINEL TEXT\n", encoding="utf-8")
            settings = SubagentSettings(prompt_files=["AGENTS.md"])
            _, sections = build_subagent_prompt(
                BRIEF, workspace=tmpdir, settings=settings,
                collect_sections=True)
            names = [section.name for section in sections]
            self.assertIn("compact_guidance_note", names)
            self.assertLess(names.index("subagent_intro"),
                            names.index("compact_guidance_note"))
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    def test_text_names_the_tool_and_the_self_contained_rule(self):
        prompt = build_subagent_prompt(BRIEF)
        # The compact tool is named, the self-contained-summary rule
        # is stated, and the mechanics describe store-backed
        # compaction - not the loop's in-memory keep-recent collapse.
        self.assertIn("compact tool", prompt)
        self.assertIn("self-contained", prompt)
        self.assertIn("nudge", prompt)
        self.assertNotIn("keep-recent", prompt)

    def test_note_follows_intro_and_precedes_guidance(self):
        # Position: right after the standing intro, before anything
        # per-run or workspace-specific, so the stable leading prefix
        # stays cacheable.
        tmpdir = tempfile.mkdtemp(prefix="ralphman-subagent-compact-")
        try:
            Path(tmpdir, "AGENTS.md").write_text(
                "GUIDANCE SENTINEL TEXT\n", encoding="utf-8")
            settings = SubagentSettings(prompt_files=["AGENTS.md"])
            prompt = build_subagent_prompt(
                BRIEF, workspace=tmpdir, settings=settings)
            self.assertLess(prompt.index("You are a subagent"),
                            prompt.index(COMPACT_GUIDANCE_NOTE))
            self.assertLess(prompt.index(COMPACT_GUIDANCE_NOTE),
                            prompt.index("GUIDANCE SENTINEL TEXT"))
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
