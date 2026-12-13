"""The v1 loop's system prompt carries the tool-precedence nudge.

``ralph/iteration.py::tool_precedence_nudge`` generates the nudge from
the loop registry's actual tool specs, and
``ralph/context.py::build_system_prompt`` appends it after the base
prompt.

Run with:  python -m unittest tests.test_v1_context_nudge -v
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ralph.context import build_system_prompt  # noqa: E402
from ralph.iteration import tool_precedence_nudge as v1_nudge  # noqa: E402
from tools.code.descriptions import supported_languages_text  # noqa: E402
from tools.loop_registry import TOOLS as LOOP_TOOL_SPECS  # noqa: E402
from tools.nudge import tool_precedence_nudge  # noqa: E402


class V1SystemPromptNudgeTest(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralph-v1-context-test-")
        self.workspace = Path(self.tmpdir)
        (self.workspace / "GOAL.md").write_text("Goal: do the thing.",
                                                encoding="utf-8")
        (self.workspace / "PROGRESS.md").write_text("(none)\n",
                                                    encoding="utf-8")
        (self.workspace / "PROMPT.md").write_text("BASE PROMPT MARKER",
                                                  encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def build(self):
        return build_system_prompt(
            workspace=self.workspace,
            prompt_path=self.workspace / "PROMPT.md",
            goal_path=self.workspace / "GOAL.md",
            progress_path=self.workspace / "PROGRESS.md",
            goal_override=None,
            shell_label="test-shell",
            nudge=v1_nudge(),
        )

    def test_prompt_contains_the_precedence_block(self):
        prompt = self.build()
        self.assertIn("Tool precedence", prompt)
        self.assertIn("1. Code tools", prompt)
        self.assertIn("2. File tools", prompt)
        self.assertIn("3. run_command", prompt)

    def test_nudge_matches_the_registry_specs(self):
        # The block is generated from the loop registry's actual specs.
        expected = tool_precedence_nudge(
            [spec["function"]["name"] for spec in LOOP_TOOL_SPECS],
            supported_languages_text())
        self.assertIn(expected, self.build())

    def test_nudge_follows_the_base_prompt(self):
        prompt = self.build()
        base_at = prompt.index("BASE PROMPT MARKER")
        nudge_at = prompt.index("Tool precedence")
        run_context_at = prompt.index("# Run context")
        self.assertLess(base_at, nudge_at)
        self.assertLess(nudge_at, run_context_at)


if __name__ == "__main__":
    unittest.main()