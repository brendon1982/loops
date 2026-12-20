"""Tests for shared/skills.py — skill resolution and the level-1 listing.

Covers the resolver contract: built-in skills resolve; a workspace
``.skills/`` skill with the same name OVERRIDES the built-in (and the
listing labels the origin); unsafe names (paths, traversal, drives)
are rejected; the ``skills`` settings enable-flag seam disables a
name everywhere.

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


def _make_skill(root: str, name: str, description: str) -> str:
    """Write ``root/name/SKILL.md`` and return the skill folder path."""
    folder = os.path.join(root, name)
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, skills.SKILL_FILE), "w",
              encoding="utf-8") as handle:
        handle.write("---\n"
                     "name: %s\n"
                     "description: %s\n"
                     "---\n\n# %s\n\nBody instructions.\n"
                     % (name, description, name))
    return folder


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
        for name in ("goal-drafting", "working-with-the-board"):
            with self.subTest(name=name):
                content, origin = skills.read_skill_text(name, None)
                self.assertEqual(origin, skills.ORIGIN_BUILT_IN)
                self.assertIn(name, content)
                self.assertIn("name:", content)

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
        content, origin = skills.read_skill_text(
            "goal-drafting", self.tmp)
        self.assertEqual(origin, skills.ORIGIN_WORKSPACE)
        self.assertIn("Workspace override description.", content)
        # The workspace skill shadows the built-in, not both.
        self.assertNotIn("## The formula", content)

    def test_workspace_skill_without_built_in_shadows_nothing(self):
        _make_skill(os.path.join(self.tmp, ".skills"),
                    "team-style", "How this team writes cards.")
        content, origin = skills.read_skill_text("team-style", self.tmp)
        self.assertEqual(origin, skills.ORIGIN_WORKSPACE)
        self.assertIn("How this team writes cards.", content)

    def test_built_ins_resolve_without_any_skills_folder(self):
        # A scoped workspace without .skills/ still resolves built-ins.
        content, origin = skills.read_skill_text("goal-drafting",
                                                 self.tmp)
        self.assertEqual(origin, skills.ORIGIN_BUILT_IN)
        self.assertIn("Goal drafting", content)

    def test_max_chars_truncates(self):
        _make_skill(os.path.join(self.tmp, ".skills"),
                    "big", "Big skill.")
        content, _ = skills.read_skill_text("big", self.tmp, max_chars=10)
        self.assertTrue(content.startswith("---"))
        self.assertIn("truncated", content)


class BuiltInBoardPlaybookTests(unittest.TestCase):
    """The built-in skills carry the board playbooks moved out of the
    note; the skill is the authoritative machine-readable copy."""

    def test_board_skill_carries_the_composition_playbooks(self):
        content, _ = skills.read_skill_text("working-with-the-board",
                                            None)
        for fragment in ("Create it in **draft**",
                         "move them all to todo at",
                         "links (`depends_on` / `blocks`), not",
                         "parks the turn",
                         "poll a watched condition",
                         "verifiable objective",
                         "feature/<feature-id>",
                         "reconcile-first sequence",
                         "cut from a stale trunk",
                         "explicit-only"):
            self.assertIn(fragment, content)


class DisabledSettingsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(
            self.tmp, ignore_errors=True))

    def test_disabled_skill_not_resolvable_or_listed(self):
        settings = {"skills": {"goal-drafting": False}}
        with self.assertRaises(ValueError):
            skills.read_skill_text("goal-drafting", self.tmp,
                                   settings=settings)
        listing = skills.build_skill_listing(settings)
        self.assertIsNotNone(listing)
        self.assertNotIn("goal-drafting", listing)

    def test_string_false_and_missing_keys_are_tolerated(self):
        settings = {"skills": {"goal-drafting": "false",
                               "other": "true", 3: False, "also": None}}
        with self.assertRaises(ValueError):
            skills.read_skill_text("goal-drafting", self.tmp,
                                   settings=settings)
        # "other"/"also"/int key disable nothing; built-ins still show.
        listing = skills.build_skill_listing(settings)
        self.assertIn("working-with-the-board", listing)

    def test_missing_malformed_settings_disable_nothing(self):
        for settings in (None, {}, {"skills": None},
                         {"skills": "nope"}, {"skills": [1, 2]}):
            with self.subTest(settings=settings):
                content, origin = skills.read_skill_text(
                    "goal-drafting", self.tmp, settings=settings)
                self.assertEqual(origin, skills.ORIGIN_BUILT_IN)


class DiscoverAndListingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(
            self.tmp, ignore_errors=True))

    def test_listing_shows_every_skill_with_origin_labels(self):
        _make_skill(os.path.join(self.tmp, ".skills"),
                    "team-style", "How this team writes cards.")
        listing = skills.build_skill_listing(workspace=self.tmp)
        self.assertIn("- goal-drafting:", listing)
        self.assertIn("(built-in)", listing)
        self.assertIn("- working-with-the-board:", listing)
        # Origin is visible, not silent: workspace origin labelled too.
        self.assertIn("- team-style: How this team writes cards. "
                      "(workspace)", listing)

    def test_override_shows_workspace_origin_only(self):
        _make_skill(os.path.join(self.tmp, ".skills"),
                    "goal-drafting", "Workspace override description.")
        listing = skills.build_skill_listing(workspace=self.tmp)
        self.assertIn("- goal-drafting: Workspace override "
                      "description. (workspace)", listing)
        # One line per name: the built-in line must not double up.
        self.assertEqual(listing.count("goal-drafting"), 1)
        self.assertNotIn("- goal-drafting: The goal-writing recipe",
                         listing)

    def test_listing_absent_when_nothing_resolves(self):
        # A workspace without .skills/ but with disabled built-ins
        # yields no listing block at all.
        settings = {"skills": {"goal-drafting": False,
                               "working-with-the-board": False}}
        self.assertIsNone(skills.build_skill_listing(settings,
                                                     workspace=self.tmp))

    def test_discover_entries_shape(self):
        _make_skill(os.path.join(self.tmp, ".skills"),
                    "team-style", "Team description.")
        entries = skills.discover_skills(self.tmp)
        names = [e["name"] for e in entries]
        # Workspace overrides come first, then non-shadowed built-ins;
        # every name appears exactly once.
        self.assertEqual(len(names), len(set(names)))
        by_name = {e["name"]: e for e in entries}
        self.assertEqual(by_name["team-style"]["origin"],
                         skills.ORIGIN_WORKSPACE)
        self.assertEqual(by_name["team-style"]["description"],
                         "Team description.")
        self.assertEqual(by_name["goal-drafting"]["origin"],
                         skills.ORIGIN_BUILT_IN)

    def test_folder_without_skill_md_is_skipped(self):
        os.makedirs(os.path.join(self.tmp, ".skills", "half-baked"))
        listing = skills.build_skill_listing(workspace=self.tmp)
        self.assertNotIn("half-baked", listing)


if __name__ == "__main__":
    unittest.main()
