"""Tests for shared/skills.py — skill resolution and the level-1 listing.

Covers the resolver contract: built-in skills resolve; a workspace
``skillsDir`` skill with the same name OVERRIDES the built-in (and the
listing labels the origin); unsafe names (paths, traversal, drives)
are rejected; the per-consumer ``skills`` enable maps
(``skills.chat`` / ``skills.loop``) disable a name for one consumer;
the loop's default-disabled board-orchestration skills; and the
legacy flat map is ignored (defaults apply).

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
        for name in ("goal-drafting", "working-with-the-board",
                     "subagent-delegation"):
            with self.subTest(name=name):
                content, origin = skills.read_skill_text(name, None)
                self.assertEqual(origin, skills.ORIGIN_BUILT_IN)
                self.assertIn(name, content)
                self.assertIn("name:", content)

    def test_custom_skills_dir_wins(self):
        _make_skill(os.path.join(self.tmp, "my-skills"),
                    "team-style", "How this team writes cards.")
        settings = {"skillsDir": "my-skills"}
        content, origin = skills.read_skill_text(
            "team-style", self.tmp, settings=settings)
        self.assertEqual(origin, skills.ORIGIN_WORKSPACE)
        self.assertIn("How this team writes cards.", content)

    def test_missing_custom_skills_dir_degrades_to_built_ins(self):
        # The configured folder does not exist: built-ins still resolve.
        settings = {"skillsDir": "no-such-folder"}
        content, origin = skills.read_skill_text(
            "goal-drafting", self.tmp, settings=settings)
        self.assertEqual(origin, skills.ORIGIN_BUILT_IN)

    def test_bad_skills_dir_value_falls_back_to_default(self):
        _make_skill(os.path.join(self.tmp, skills.WORKSPACE_DIR_NAME),
                    "team-style", "Default folder.")
        for bad in (None, 5, "", "   ", []):
            with self.subTest(bad=bad):
                settings = {"skillsDir": bad}
                content, origin = skills.read_skill_text(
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
                         "Ordering lives in links (`depends_on`), not",
                         "parks the turn",
                         "poll a watched condition",
                         "verifiable objective",
                         "feature/<feature-id>",
                         "reconcile-first sequence",
                         "cut from a stale trunk",
                         "explicit-only"):
            self.assertIn(fragment, content)


class DisabledSettingsTests(unittest.TestCase):
    """The per-consumer enable maps (``skills.chat`` / ``skills.loop``)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(
            self.tmp, ignore_errors=True))

    def test_disabled_skill_not_resolvable_or_listed(self):
        settings = {"skills": {"chat": {"goal-drafting": False}}}
        with self.assertRaises(ValueError):
            skills.read_skill_text("goal-drafting", self.tmp,
                                   settings=settings)
        listing = skills.build_skill_listing(settings)
        self.assertIsNotNone(listing)
        self.assertNotIn("goal-drafting", listing)

    def test_string_false_and_malformed_entries_are_tolerated(self):
        # The malformed part ("other"/"also"/int key) is ignored; the
        # malformed-but-safe "goal-drafting": "false" still disables.
        settings = {"skills": {"chat": {"goal-drafting": "false",
                                        "other": "true",
                                        3: False, "also": None}}}
        with self.assertRaises(ValueError):
            skills.read_skill_text("goal-drafting", self.tmp,
                                   settings=settings,
                                   consumer="chat")
        # "other"/"also"/int key disable nothing; built-ins still show.
        listing = skills.build_skill_listing(settings)
        self.assertIn("working-with-the-board", listing)

    def test_missing_malformed_settings_disable_nothing_for_chat(self):
        for settings in (None, {}, {"skills": None},
                         {"skills": "nope"}, {"skills": [1, 2]},
                         {"skills": {"chat": "nope"}},
                         {"skills": {"chat": None}}):
            with self.subTest(settings=settings):
                content, origin = skills.read_skill_text(
                    "goal-drafting", self.tmp, settings=settings)
                self.assertEqual(origin, skills.ORIGIN_BUILT_IN)
                # Chat defaults disable nothing: the listing shows both.
                listing = skills.build_skill_listing(
                    settings, workspace=self.tmp)
                self.assertIn("goal-drafting", listing)
                self.assertIn("working-with-the-board", listing)

    def test_maps_are_isolated_per_consumer(self):
        # Chat disables goal-drafting; the loop map is unaffected —
        # a loop-side True flips goal-drafting back on even though
        # the chat map disabled it, and the loop default-off pair
        # (working-with-the-board) stays off.
        settings = {"skills": {"chat": {"goal-drafting": False},
                               "loop": {"goal-drafting": True}}}
        content, origin = skills.read_skill_text(
            "goal-drafting", self.tmp, settings=settings,
            consumer="loop")
        self.assertEqual(origin, skills.ORIGIN_BUILT_IN)
        listing = skills.build_skill_listing(settings, consumer="loop")
        self.assertIn("goal-drafting", listing)
        self.assertNotIn("working-with-the-board", listing)
        # Chat side: the chat map disables goal-drafting, and the
        # loop map's True does not leak into the chat consumer.
        chat_listing = skills.build_skill_listing(settings)
        self.assertNotIn("goal-drafting", chat_listing)

    def test_loop_disable_does_not_affect_chat(self):
        settings = {"skills": {"loop": {"team-style": False}}}
        _make_skill(os.path.join(self.tmp, ".skills"),
                    "team-style", "How this team writes cards.")
        # Chat ignores the loop map: the workspace skill resolves.
        content, origin = skills.read_skill_text(
            "team-style", self.tmp, settings=settings)
        self.assertEqual(origin, skills.ORIGIN_WORKSPACE)
        listing = skills.build_skill_listing(settings, workspace=self.tmp)
        self.assertIn("team-style", listing)
        # For the loop consumer, the disabled name is filtered out
        # (and the loop-default pair stays off, so nothing lists).
        loop_listing = skills.build_skill_listing(settings,
                                                  workspace=self.tmp,
                                                  consumer="loop")
        self.assertNotIn("team-style", loop_listing or "")

    def test_loop_defaults_disable_board_orchestration_skills(self):
        # Loop consumer, no settings: everything enabled EXCEPT the
        # board-orchestration pair (subagent-delegation is a chat
        # playbook and stays on for the loop).
        listing = skills.build_skill_listing(workspace=self.tmp,
                                             consumer="loop")
        self.assertIsNotNone(listing)
        self.assertIn("subagent-delegation", listing)
        self.assertNotIn("goal-drafting", listing)
        self.assertNotIn("working-with-the-board", listing)
        with self.assertRaises(ValueError):
            skills.read_skill_text("goal-drafting", self.tmp,
                                   consumer="loop")
        with self.assertRaises(ValueError):
            skills.read_skill_text("working-with-the-board", self.tmp,
                                   consumer="loop")

    def test_loop_enable_overrides_the_default_disabled_set(self):
        settings = {"skills": {"loop": {"goal-drafting": True}}}
        content, origin = skills.read_skill_text(
            "goal-drafting", self.tmp, settings=settings,
            consumer="loop")
        self.assertEqual(origin, skills.ORIGIN_BUILT_IN)
        listing = skills.build_skill_listing(settings, consumer="loop")
        self.assertIn("goal-drafting", listing)
        # The other default-off skill is still off.
        self.assertNotIn("working-with-the-board", listing)

    def test_legacy_flat_map_is_ignored_defaults_apply(self):
        # A flat map carries no per-consumer preference: it is ignored
        # entirely and the per-consumer defaults apply.
        settings = {"skills": {"goal-drafting": False,
                               "working-with-the-board": True}}
        listing = skills.build_skill_listing(settings, workspace=self.tmp)
        # Chat defaults: everything enabled (the flat flags are dead).
        self.assertIn("goal-drafting", listing)
        self.assertIn("working-with-the-board", listing)
        # Loop defaults: the board-orchestration pair stays off (the
        # chat playbook subagent-delegation still lists).
        loop_listing = skills.build_skill_listing(settings,
                                                  consumer="loop")
        self.assertIn("subagent-delegation", loop_listing)
        self.assertNotIn("goal-drafting", loop_listing)
        self.assertNotIn("working-with-the-board", loop_listing)

    def test_disabled_names_include_unknown_but_safe_entries(self):
        # A disabled entry for a name not currently resolvable still
        # surfaces in the disabled set (list_all_skills has nothing to
        # attach it to, but _disabled_names keeps the intent).
        settings = {"skills": {"chat": {"renamed-away": False}}}
        disabled = skills._disabled_names(settings, "chat")
        self.assertIn("renamed-away", disabled)


class SubagentConsumerTests(unittest.TestCase):
    """The ``subagent`` consumer: every built-in OFF by default, an
    explicit ``True`` opts one in (the inverse of chat's default)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(
            self.tmp, ignore_errors=True))

    def test_built_ins_resolve_nothing_by_default(self):
        listing = skills.build_skill_listing(workspace=self.tmp,
                                             consumer="subagent")
        self.assertIsNone(listing)
        for name in ("goal-drafting", "working-with-the-board",
                     "subagent-delegation"):
            with self.subTest(name=name):
                with self.assertRaises(ValueError):
                    skills.read_skill_text(name, self.tmp,
                                           consumer="subagent")

    def test_explicit_enable_opts_a_built_in_in(self):
        settings = {"skills": {"subagent": {"goal-drafting": True}}}
        content, origin = skills.read_skill_text(
            "goal-drafting", self.tmp, settings=settings,
            consumer="subagent")
        self.assertEqual(origin, skills.ORIGIN_BUILT_IN)
        listing = skills.build_skill_listing(settings,
                                             consumer="subagent")
        self.assertIn("goal-drafting", listing)
        # The other built-ins are still off: the enable is per name.
        self.assertNotIn("working-with-the-board", listing)
        self.assertNotIn("subagent-delegation", listing)

    def test_workspace_skill_override_kept_for_subagent(self):
        # Override order is workspace-then-built-in: an enabled
        # workspace skill shadows the built-in of the same name.
        _make_skill(os.path.join(self.tmp, ".skills"),
                    "goal-drafting", "Workspace override description.")
        settings = {"skills": {"subagent": {"goal-drafting": True}}}
        content, origin = skills.read_skill_text(
            "goal-drafting", self.tmp, settings=settings,
            consumer="subagent")
        self.assertEqual(origin, skills.ORIGIN_WORKSPACE)
        self.assertIn("Workspace override description.", content)

    def test_subagent_map_disabled_entry_filters_workspace_skill(self):
        _make_skill(os.path.join(self.tmp, ".skills"),
                    "team-style", "How this team writes cards.")
        settings = {"skills": {"subagent": {"team-style": False}}}
        with self.assertRaises(ValueError):
            skills.read_skill_text("team-style", self.tmp,
                                   settings=settings,
                                   consumer="subagent")
        # Other consumers still see it (the maps are isolated).
        listing = skills.build_skill_listing(settings, workspace=self.tmp)
        self.assertIn("team-style", listing)

    def test_legacy_flat_map_is_ignored_for_subagent(self):
        # Flat name -> bool entries carry no per-consumer preference:
        # the subagent defaults (everything built-in off) apply.
        settings = {"skills": {"goal-drafting": True}}
        listing = skills.build_skill_listing(settings, workspace=self.tmp,
                                             consumer="subagent")
        self.assertIsNone(listing)
        with self.assertRaises(ValueError):
            skills.read_skill_text("goal-drafting", self.tmp,
                                   settings=settings,
                                   consumer="subagent")

    def test_consumer_maps_are_isolated_from_chat_and_loop(self):
        # A chat-side True does not leak into the subagent consumer
        # and vice versa.
        settings = {"skills": {"chat": {"goal-drafting": True},
                               "subagent": {"goal-drafting": False}}}
        content, origin = skills.read_skill_text("goal-drafting", self.tmp,
                                                 settings=settings)
        self.assertEqual(origin, skills.ORIGIN_BUILT_IN)  # chat resolves.
        with self.assertRaises(ValueError):
            skills.read_skill_text("goal-drafting", self.tmp,
                                   settings=settings,
                                   consumer="subagent")

    def test_chat_and_loop_defaults_unchanged(self):
        # Regression pin: the default-disabled refactor preserved both
        # existing consumers' behaviour. Chat: everything on. Loop:
        # the board-orchestration pair off, the rest on.
        chat_listing = skills.build_skill_listing(workspace=self.tmp)
        self.assertIn("goal-drafting", chat_listing)
        self.assertIn("working-with-the-board", chat_listing)
        self.assertIn("subagent-delegation", chat_listing)
        loop_listing = skills.build_skill_listing(workspace=self.tmp,
                                                  consumer="loop")
        self.assertIn("subagent-delegation", loop_listing)
        self.assertNotIn("goal-drafting", loop_listing)
        self.assertNotIn("working-with-the-board", loop_listing)


class SubagentDelegationSkillTests(unittest.TestCase):
    """The delegation skill is discoverable, resolvable, and visible in
    the level-1 listing (an empty description is invisible to the model
    at decision time)."""

    def test_discovered_for_chat_and_resolves(self):
        entries = skills.discover_skills(None)
        names = [e["name"] for e in entries]
        self.assertIn("subagent-delegation", names)
        entry = next(e for e in entries
                     if e["name"] == "subagent-delegation")
        self.assertEqual(entry["origin"], skills.ORIGIN_BUILT_IN)
        self.assertTrue(entry["description"].strip())
        content, origin = skills.read_skill_text(
            "subagent-delegation", None)
        self.assertEqual(origin, skills.ORIGIN_BUILT_IN)
        self.assertIn("name: subagent-delegation", content)

    def test_listing_line_renders_with_description(self):
        listing = skills.build_skill_listing()
        self.assertIsNotNone(listing)
        self.assertIn("- subagent-delegation: ", listing)
        # The listing line carries the description, not just the name.
        line = next(line for line in listing.splitlines()
                    if line.startswith("- subagent-delegation:"))
        description = line.split(": ", 1)[1].rsplit(" (built-in)", 1)[0]
        self.assertTrue(description.strip())
        self.assertTrue(line.endswith("(built-in)"))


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
        # A workspace without a skills folder but with disabled
        # built-ins yields no listing block at all.
        settings = {"skills": {"chat": {"goal-drafting": False,
                                        "working-with-the-board": False}}}
        listing = skills.build_skill_listing(settings,
                                             workspace=self.tmp)
        # The built-in set is no longer just that pair: the disabled
        # pair is gone, but the other built-ins still list.
        self.assertNotIn("goal-drafting", listing)
        self.assertNotIn("working-with-the-board", listing)
        self.assertIn("subagent-delegation", listing)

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
