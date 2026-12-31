"""Tests for shared/skills.py — skill resolution (area: resolution).

Covers the resolver contract: built-in skills resolve; a workspace
``skillsDir`` skill with the same name OVERRIDES the built-in; unsafe
names (paths, traversal, drives) are rejected; the reported skill
directory is the absolute skill folder. The per-consumer ``skills``
enable maps, the consumer defaults, and the level-1 listing surface
live in ``test_skills_settings.py`` (the area split this module
preserves test by test).

Run with:  python -m unittest shared.tests.test_skills -v
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

# Allow running this module directly as well as via discovery from the
# repository root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from shared import skills
from shared.tests.skills_helpers import make_skill as _make_skill


class SafeNameTests(unittest.TestCase):
    def test_plain_names_accepted(self):
        for name in ("goal-drafting", "my_skill", "v1.2", "a"):
            with self.subTest(name=name):
                self.assertTrue(skills.is_safe_skill_name(name))

    def test_paths_traversal_and_drives_rejected(self):
        bad = [
            "", "   ", "..", ".", None, 3,
            "../secret", "a/b", "a\\b", "/etc/passwd", "C:/x", "C:\\x",
            "\\\\server\\share", "leading space", "trailing ", "na/me\\x",
        ]
        for name in bad:
            with self.subTest(name=name):
                self.assertFalse(skills.is_safe_skill_name(name))


class ReadSkillTextTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(
            self.tmp, ignore_errors=True))

    def test_built_in_skills_resolve(self):
        for name in ("goal-drafting", "working-with-the-board",
                     "subagent-delegation"):
            with self.subTest(name=name):
                content, origin, _dir = skills.read_skill_text(name, None)
                self.assertEqual(origin, skills.ORIGIN_BUILT_IN)
                self.assertIn(name, content)
                self.assertIn("name:", content)

    def test_custom_skills_dir_wins(self):
        _make_skill(os.path.join(self.tmp, "my-skills"),
                    "team-style", "How this team writes cards.")
        settings = {"skillsDir": "my-skills"}
        content, origin, _dir = skills.read_skill_text(
            "team-style", self.tmp, settings=settings)
        self.assertEqual(origin, skills.ORIGIN_WORKSPACE)
        self.assertIn("How this team writes cards.", content)

    def test_missing_custom_skills_dir_degrades_to_built_ins(self):
        # The configured folder does not exist: built-ins still resolve.
        settings = {"skillsDir": "no-such-folder"}
        content, origin, _dir = skills.read_skill_text(
            "goal-drafting", self.tmp, settings=settings)
        self.assertEqual(origin, skills.ORIGIN_BUILT_IN)

    def test_bad_skills_dir_value_falls_back_to_default(self):
        _make_skill(os.path.join(self.tmp, skills.WORKSPACE_DIR_NAME),
                    "team-style", "Default folder.")
        for bad in (None, 5, "", "   ", []):
            with self.subTest(bad=bad):
                settings = {"skillsDir": bad}
                content, origin, _dir = skills.read_skill_text(
                    "team-style", self.tmp, settings=settings)
                self.assertEqual(origin, skills.ORIGIN_WORKSPACE)
                self.assertIn("Default folder.", content)

    def test_missing_name_errors_cleanly(self):
        with self.assertRaises(ValueError) as ctx:
            skills.read_skill_text("no-such-skill", self.tmp)
        self.assertIn("no-such-skill", str(ctx.exception))

    def test_unsafe_names_rejected_by_read(self):
        for name in ("../goal-drafting", "C:\\evil", "a/b", "..\\x"):
            with self.subTest(name=name):
                with self.assertRaises(ValueError):
                    skills.read_skill_text(name, self.tmp)

    def test_workspace_skill_found_and_overrides_built_in(self):
        _make_skill(os.path.join(self.tmp, ".skills"),
                    "goal-drafting", "Workspace override description.")
        content, origin, _dir = skills.read_skill_text(
            "goal-drafting", self.tmp)
        self.assertEqual(origin, skills.ORIGIN_WORKSPACE)
        self.assertIn("Workspace override description.", content)
        # The workspace skill shadows the built-in, not both.
        self.assertNotIn("## The formula", content)

    def test_workspace_skill_without_built_in_shadows_nothing(self):
        _make_skill(os.path.join(self.tmp, ".skills"),
                    "team-style", "How this team writes cards.")
        content, origin, _dir = skills.read_skill_text("team-style", self.tmp)
        self.assertEqual(origin, skills.ORIGIN_WORKSPACE)
        self.assertIn("How this team writes cards.", content)

    def test_built_ins_resolve_without_any_skills_folder(self):
        # A scoped workspace without .skills/ still resolves built-ins.
        content, origin, _dir = skills.read_skill_text("goal-drafting",
                                                 self.tmp)
        self.assertEqual(origin, skills.ORIGIN_BUILT_IN)
        self.assertIn("Goal drafting", content)

    def test_directory_is_the_absolute_skill_folder(self):
        # The resolver reports where the skill lives so callers can
        # surface bundled resources (scripts, docs) to the agent.
        _make_skill(os.path.join(self.tmp, ".skills"),
                    "team-style", "How this team writes cards.")
        content, origin, directory = skills.read_skill_text(
            "team-style", self.tmp)
        expected = os.path.join(self.tmp, skills.WORKSPACE_DIR_NAME,
                                "team-style")
        self.assertEqual(origin, skills.ORIGIN_WORKSPACE)
        self.assertEqual(directory, expected)
        self.assertTrue(os.path.isfile(
            os.path.join(directory, skills.SKILL_FILE)))

    def test_built_in_directory_is_absolute_under_the_builtin_root(self):
        content, origin, directory = skills.read_skill_text(
            "goal-drafting", None)
        self.assertEqual(origin, skills.ORIGIN_BUILT_IN)
        self.assertEqual(directory,
                         os.path.join(skills.BUILT_IN_ROOT,
                                      "goal-drafting"))
        self.assertTrue(os.path.isabs(directory))
        self.assertTrue(os.path.isfile(
            os.path.join(directory, skills.SKILL_FILE)))

    def test_max_chars_truncates(self):
        _make_skill(os.path.join(self.tmp, ".skills"),
                    "big", "Big skill.")
        content, _, _dir = skills.read_skill_text("big", self.tmp, max_chars=10)
        self.assertTrue(content.startswith("---"))
        self.assertIn("truncated", content)


class BuiltInBoardPlaybookTests(unittest.TestCase):
    """The built-in skills carry the board playbooks moved out of the
    note; the skill is the authoritative machine-readable copy."""

    def test_board_skill_carries_the_composition_playbooks(self):
        content, _, _dir = skills.read_skill_text("working-with-the-board",
                                            None)
        for fragment in ("Create it in **draft**",
                         "move them all to todo at",
                         "Ordering lives in links (`depends_on`), not",
                         "parks the turn",
                         "poll a watched condition",
                         "verifiable objective",
                         "feature/<feature-id>",
                         "reconcile-first sequence",
                         "cut from a stale trunk",
                         "explicit-only"):
            self.assertIn(fragment, content)


if __name__ == "__main__":
    unittest.main()
