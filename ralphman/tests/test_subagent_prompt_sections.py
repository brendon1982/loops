#!/usr/bin/env python3
"""The subagent system prompt's section recipe.

``build_subagent_prompt`` accumulates its prompt as a list of named
sections (``PromptComposer`` — the same seam the chat and loop builders
use); joining every section's text with ``"\\n\\n"`` must reproduce the
composed prompt byte-identically. These tests pin that contract with
defaults and with the conditional sections (brief context, guidance,
skills listing) in play.

Run with:  python -m unittest ralphman.tests.test_subagent_prompt_sections -v
"""

import os
import shutil
import sys
import tempfile
from pathlib import Path
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from shared import network_guard  # noqa: E402


def setUpModule():
    """Install the per-module network guard."""
    network_guard.setUpModule()


def tearDownModule():
    """Uninstall the per-module network guard."""
    network_guard.tearDownModule()

from ralphman.subagent.prompt import build_subagent_prompt  # noqa: E402
from ralphman.subagent.settings import SubagentSettings  # noqa: E402

BRIEF = ("STANDINGS MARKER: keep the board tidy.\n\n"
         "## Task\n\nDo the actual thing.\n")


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
        self.assertEqual(names, ["subagent_intro"])
        self.assertTrue(all(section.condition for section in sections))
        self.assertTrue(all(section.provenance for section in sections))
        joined = "\n\n".join(section.text for section in sections)
        self.assertEqual(joined, prompt)
        self.assertEqual(build_subagent_prompt("## Task\n\nDo the thing."),
                         prompt)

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
            ["subagent_intro", "project_guidance_hint",
             "guidance:AGENTS.md", "skills_listing", "brief_context"])
        joined = "\n\n".join(section.text for section in sections)
        self.assertEqual(joined, prompt)
        self.assertIn("GUIDANCE SENTINEL TEXT", joined)
        self.assertIn("STANDINGS MARKER", joined)
        self.assertNotIn("Current iteration", prompt)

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
            ["subagent_intro", "guidance:AGENTS.md", "brief_context"])
        joined = "\n\n".join(section.text for section in sections)
        self.assertEqual(joined, prompt)

    def test_plain_return_unchanged_with_collect_sections_off(self):
        # Existing callers keep the plain string return.
        self.assertIsInstance(build_subagent_prompt(BRIEF), str)


if __name__ == "__main__":
    unittest.main()
