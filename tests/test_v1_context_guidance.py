"""The v1 loop's system prompt injects workspace guidance files.

``ralph/context.py::build_guidance_section`` reads the workspace's
``AGENTS.md`` (a fixed list, because the v1 island cannot import the
shared prompt-files helper) and ``build_system_prompt`` places the
section between the tool-precedence nudge and the run context.

Run with:  python -m unittest tests.test_v1_context_guidance -v
"""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from ralph.context import (  # noqa: E402
    GUIDANCE_FILES,
    build_guidance_section,
    build_system_prompt,
)


class V1GuidanceSectionTest(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralph-v1-guidance-test-")
        self.workspace = Path(self.tmpdir)
        (self.workspace / "GOAL.md").write_text("Goal: do the thing.",
                                                encoding="utf-8")
        (self.workspace / "PROGRESS.md").write_text("(none)\n",
                                                    encoding="utf-8")
        (self.workspace / "PROMPT.md").write_text("BASE PROMPT MARKER",
                                                  encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def build(self, **kwargs):
        return build_system_prompt(
            workspace=self.workspace,
            prompt_path=self.workspace / "PROMPT.md",
            goal_path=self.workspace / "GOAL.md",
            progress_path=self.workspace / "PROGRESS.md",
            goal_override=None,
            shell_label="test-shell",
            nudge="NUDGE MARKER",
            **kwargs,
        )

    def test_guidance_section_present_when_file_exists(self):
        (self.workspace / "AGENTS.md").write_text(
            "# Conventions\n- Be tidy.", encoding="utf-8")
        prompt = self.build()
        self.assertIn("## Project guidance", prompt)
        self.assertIn("### AGENTS.md", prompt)
        self.assertIn("- Be tidy.", prompt)

    def test_guidance_section_omitted_when_file_missing(self):
        prompt = self.build()
        self.assertNotIn("## Project guidance", prompt)

    def test_guidance_sits_between_nudge_and_run_context(self):
        (self.workspace / "AGENTS.md").write_text("# Conventions",
                                                  encoding="utf-8")
        prompt = self.build()
        nudge_at = prompt.index("NUDGE MARKER")
        guidance_at = prompt.index("## Project guidance")
        run_context_at = prompt.index("# Run context")
        self.assertLess(nudge_at, guidance_at)
        self.assertLess(guidance_at, run_context_at)

    def test_per_file_cap_truncates(self):
        (self.workspace / "AGENTS.md").write_text("x" * 9000,
                                                  encoding="utf-8")
        section = build_guidance_section(self.workspace, per_file_cap=100)
        self.assertIsNotNone(section)
        self.assertIn("truncated", section)
        self.assertLess(len(section), 400)

    def test_default_guidance_files_is_agents_md(self):
        self.assertEqual(GUIDANCE_FILES, ("AGENTS.md",))


if __name__ == "__main__":
    unittest.main()
