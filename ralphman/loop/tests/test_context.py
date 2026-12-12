"""System-prompt builder tests: the ``## Project guidance`` section.

Run with:  python -m unittest ralphman.loop.tests.test_context -v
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

from ralphman.loop.context import build_system_prompt  # noqa: E402

GOAL = "Goal: do the thing."


class GuidanceSectionTest(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-loop-context-test-")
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
            shell_label="test-shell",
            instructions="BASE INSTRUCTIONS MARKER",
        )
        kwargs.update(overrides)
        return build_system_prompt(**kwargs)

    def test_guidance_section_present_when_file_exists(self):
        (self.workspace / "AGENTS.md").write_text(
            "GUIDANCE SENTINEL TEXT", encoding="utf-8")
        prompt = self.build(
            prompt_files=["AGENTS.md"],
            project_guidance_hint="FOLLOW THE CONVENTIONS.")
        self.assertIn("## Project guidance", prompt)
        self.assertIn("FOLLOW THE CONVENTIONS.", prompt)
        self.assertIn("### AGENTS.md", prompt)
        self.assertIn("GUIDANCE SENTINEL TEXT", prompt)

    def test_guidance_section_absent_when_prompt_files_empty(self):
        (self.workspace / "AGENTS.md").write_text(
            "GUIDANCE SENTINEL TEXT", encoding="utf-8")
        prompt = self.build(prompt_files=[])
        self.assertNotIn("## Project guidance", prompt)
        self.assertNotIn("GUIDANCE SENTINEL TEXT", prompt)

    def test_guidance_section_absent_when_no_file_exists(self):
        prompt = self.build(prompt_files=["MISSING.md"])
        self.assertNotIn("## Project guidance", prompt)

    def test_guidance_section_omitted_hint_when_blank(self):
        (self.workspace / "AGENTS.md").write_text(
            "GUIDANCE SENTINEL TEXT", encoding="utf-8")
        prompt = self.build(prompt_files=["AGENTS.md"],
                            project_guidance_hint="   ")
        self.assertIn("## Project guidance", prompt)
        self.assertNotIn("FOLLOW THE CONVENTIONS", prompt)

    def test_guidance_section_comes_after_base_before_run_context(self):
        (self.workspace / "AGENTS.md").write_text(
            "GUIDANCE SENTINEL TEXT", encoding="utf-8")
        prompt = self.build(prompt_files=["AGENTS.md"])
        base_at = prompt.index("BASE INSTRUCTIONS MARKER")
        guidance_at = prompt.index("## Project guidance")
        run_context_at = prompt.index("# Run context")
        self.assertLess(base_at, guidance_at)
        self.assertLess(guidance_at, run_context_at)

    def test_prompt_file_limit_truncates_content(self):
        (self.workspace / "AGENTS.md").write_text(
            "y" * 500, encoding="utf-8")
        prompt = self.build(prompt_files=["AGENTS.md"],
                            prompt_file_limit=100)
        self.assertIn("... [truncated]", prompt)
        self.assertNotIn("y" * 500, prompt)

    def test_no_guidance_section_by_default(self):
        # Without ``prompt_files`` the builder keeps the old shape:
        # base instructions straight into ``# Run context``.
        prompt = self.build()
        self.assertNotIn("## Project guidance", prompt)
        self.assertIn("# Run context", prompt)


if __name__ == "__main__":
    unittest.main()