"""The v2 loop's system prompt carries the tool-precedence nudge.

``ralphman/loop/context.py::build_system_prompt`` appends the nudge
generated from the v2 loop registry's actual tool specs after the base
prompt (before the guidance section and ``# Run context``).

Run with:  python -m unittest ralphman.loop.tests.test_context_nudge -v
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
from tools.code.descriptions import supported_languages_text  # noqa: E402
from tools.loop_registry_v2 import TOOLS as LOOP_TOOL_SPECS  # noqa: E402
from tools.nudge import tool_precedence_nudge  # noqa: E402

GOAL = "Goal: do the thing."


class V2SystemPromptNudgeTest(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-loop-nudge-test-")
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

    def test_prompt_contains_the_precedence_block(self):
        prompt = self.build()
        self.assertIn("Tool precedence", prompt)
        self.assertIn("1. Code tools", prompt)
        self.assertIn("2. File tools", prompt)
        self.assertIn("3. run_command", prompt)

    def test_nudge_matches_the_registry_specs(self):
        expected = tool_precedence_nudge(
            [spec["function"]["name"] for spec in LOOP_TOOL_SPECS],
            supported_languages_text())
        self.assertIn(expected, self.build())

    def test_nudge_follows_base_and_precedes_guidance_and_context(self):
        (self.workspace / "AGENTS.md").write_text(
            "GUIDANCE SENTINEL TEXT", encoding="utf-8")
        prompt = self.build(prompt_files=["AGENTS.md"],
                            project_guidance_hint="FOLLOW THE CONVENTIONS.")
        base_at = prompt.index("BASE INSTRUCTIONS MARKER")
        nudge_at = prompt.index("Tool precedence")
        guidance_at = prompt.index("## Project guidance")
        run_context_at = prompt.index("# Run context")
        self.assertLess(base_at, nudge_at)
        self.assertLess(nudge_at, guidance_at)
        self.assertLess(guidance_at, run_context_at)


if __name__ == "__main__":
    unittest.main()