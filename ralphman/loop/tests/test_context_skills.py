"""The loop system prompt carries the level-1 skills listing.

``build_system_prompt`` appends ``shared.skills.build_skill_listing``
resolved against the run's workspace with the ``loop`` consumer's
enable map: the loop defaults (``goal-drafting`` and
``working-with-the-board`` disabled) apply automatically, a
``skillsDir`` override changes which folder the workspace skills come
from, and a loop running in a feature worktree resolves against the
worktree's skills folder (the engine receives the worktree path as
its ``workspace``). Omitted entirely when nothing resolves.

Run with:  python -m unittest ralphman.loop.tests.test_context_skills -v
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

import shared.skills as skills  # noqa: E402
from ralphman.loop.context import build_system_prompt  # noqa: E402

GOAL = "Goal: do the thing."


def _make_skill(root: str, name: str, description: str) -> None:
    """Write ``root/name/SKILL.md`` with frontmatter."""
    folder = os.path.join(root, name)
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "SKILL.md"), "w",
              encoding="utf-8") as handle:
        handle.write("---\nname: %s\ndescription: %s\n---\n\n"
                     "Body instructions.\n" % (name, description))


class SkillsListingPromptTest(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-loop-skills-test-")
        self.workspace = Path(self.tmpdir)
        (self.workspace / "GOAL.md").write_text(GOAL, encoding="utf-8")
        (self.workspace / "PROGRESS.md").write_text("nothing\n",
                                                    encoding="utf-8")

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

    def test_listing_block_rides_the_system_prompt(self):
        # With a resolvable workspace skill, the prompt carries exactly
        # the listing the shared builder returns for the loop consumer
        # (no drift between the two), including the read_skill framing
        # line.
        _make_skill(os.path.join(self.tmpdir, ".skills"), "team-style",
                    "How this team writes cards.")
        prompt = self.build()
        expected = skills.build_skill_listing(None, workspace=self.workspace,
                                              consumer="loop")
        self.assertIsNotNone(expected)
        self.assertIn(expected, prompt)
        self.assertIn("read one with the read_skill tool", prompt)

    def test_loop_defaults_keep_board_orchestration_skills_out(self):
        _make_skill(os.path.join(self.tmpdir, ".skills"), "team-style",
                    "How this team writes cards.")
        prompt = self.build()
        listing_at = prompt.index("Skills available")
        tail = prompt[listing_at:]
        self.assertNotIn("goal-drafting", tail)
        self.assertNotIn("working-with-the-board", tail)

    def test_loop_map_can_enable_a_default_off_skill(self):
        prompt = self.build(
            skills={"loop": {"working-with-the-board": True}})
        self.assertIn("working-with-the-board", prompt)

    def test_listing_matches_the_shared_builder_for_a_workspace_skill(self):
        _make_skill(os.path.join(self.tmpdir, ".skills"), "team-style",
                    "How this team writes cards.")
        prompt = self.build()
        expected = skills.build_skill_listing(None, workspace=self.workspace,
                                              consumer="loop")
        self.assertIn("- team-style: How this team writes cards. "
                      "(workspace)", prompt)
        self.assertIn(expected, prompt)

    def test_skills_dir_setting_changes_the_workspace_folder(self):
        _make_skill(os.path.join(self.tmpdir, "team-skills"),
                    "custom-dir-skill", "Custom folder skill.")
        # With the configured folder the custom skill resolves ...
        prompt = self.build(skills_dir="team-skills")
        self.assertIn("- custom-dir-skill", prompt)
        # ... and without the setting the default folder does not see it.
        prompt_default = self.build()
        self.assertNotIn("custom-dir-skill", prompt_default)

    def test_listing_when_every_default_off_skill_is_disabled(self):
        # No workspace skills and both built-ins default-off for the
        # loop consumer: the board pair stays out, but the chat
        # playbook subagent-delegation is not in the default-off set,
        # so the listing still renders with it alone.
        prompt = self.build(
            skills={"loop": {"goal-drafting": False,
                             "working-with-the-board": False}})
        self.assertIn("Skills available", prompt)
        self.assertNotIn("goal-drafting", prompt)
        self.assertNotIn("working-with-the-board", prompt)
        self.assertIn("- subagent-delegation:", prompt)

    def test_worktree_run_resolves_the_worktrees_skills_folder(self):
        # A loop running in a feature worktree receives the worktree
        # path as its workspace; skills resolve from that root.
        worktree = Path(self.tmpdir) / "worktree"
        worktree.mkdir()
        _make_skill(os.path.join(str(worktree), ".skills"),
                    "worktree-skill", "Skills in the worktree.")
        prompt = self.build(workspace=worktree)
        self.assertIn("- worktree-skill", prompt)
        # The run-context line names the worktree as the workspace.
        self.assertIn("Workspace: %s" % worktree, prompt)


if __name__ == "__main__":
    unittest.main()
