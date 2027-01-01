#!/usr/bin/env python3
"""The chat system message carries the level-1 skills listing.

``build_chat_messages`` appends the skills listing (``shared.skills.
build_skill_listing``) right after ``BOARD_GUIDANCE_NOTE``, on its own
condition: the listing rides on every system message whenever there
are skills to show, whatever the offered tool specs are. Only the
classifier's trimmed-history path (no tool specs at all) gets no
listing. The listing labels each skill's origin so a workspace
override is visible.

Run with:  python -m unittest ralphman.tests.chat_engine.test_chat_engine_skills_listing -v
"""

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Per-module guards (network + chat-store flush), installed below.
from ralphman.shared import chat_store_guard, network_guard  # noqa: E402


def setUpModule():
    """Install both per-module guards (network + chat-store flush)."""
    network_guard.setUpModule()
    chat_store_guard.setUpModule()


def tearDownModule():
    """Uninstall both per-module guards; the store guard reports leaks."""
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()


import ralphman.chat_engine  # noqa: E402
chat_engine = ralphman.chat_engine  # noqa: F811
from ralphman.shared import skills as skills_module  # noqa: E402
from tools.chat_support.chat_registry import TOOLS as CHAT_TOOL_SPECS  # noqa: E402

_BOARD_SPEC = {"function": {"name": "goal_list"}}
_NONBOARD_SPECS = [
    {"function": {"name": "run_command"}},
    {"function": {"name": "read_file"}},
]


def _make_skill(root: str, name: str, description: str) -> None:
    """Write ``root/name/SKILL.md`` into the given skill root."""
    folder = os.path.join(root, name)
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "SKILL.md"), "w",
              encoding="utf-8") as handle:
        handle.write("---\nname: %s\ndescription: %s\n---\n\n"
                     "Body.\n" % (name, description))


class BuildChatMessagesSkillsListingTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self._tmp, ignore_errors=True)

    def test_listing_present_when_specs_include_a_board_tool(self):
        built = chat_engine.build_chat_messages([], tool_specs=[
            _NONBOARD_SPECS[0], _BOARD_SPEC])
        system = built[0]["content"]
        # Both built-ins are always resolvable (server-shipped).
        self.assertIn("goal-drafting", system)
        self.assertIn("working-with-the-board", system)
        self.assertIn("(built-in)", system)

    def test_listing_present_with_the_full_chat_registry(self):
        built = chat_engine.build_chat_messages([], tool_specs=CHAT_TOOL_SPECS)
        self.assertIn("goal-drafting", built[0]["content"])

    def test_listing_absent_when_tool_specs_is_none(self):
        # The classifier's trimmed-history path passes no tool specs.
        built = chat_engine.build_chat_messages([])
        self.assertNotIn("Skills available", built[0]["content"])

    def test_listing_present_when_specs_carry_only_non_board_tools(self):
        # Skills are not board knowledge: a tool set without a board
        # tool still gets the listing.
        built = chat_engine.build_chat_messages([], tool_specs=_NONBOARD_SPECS)
        self.assertIn("Skills available", built[0]["content"])
        self.assertIn("goal-drafting", built[0]["content"])

    def test_listing_shows_workspace_override_origin(self):
        _make_skill(os.path.join(self._tmp, ".skills"), "goal-drafting",
                    "Workspace override description.")
        built = chat_engine.build_chat_messages(
            [], workspace=self._tmp, tool_specs=[_BOARD_SPEC])
        system = built[0]["content"]
        self.assertIn("- goal-drafting: Workspace override "
                      "description. (workspace)", system)
        # One line per name: the built-in description does not also show.
        self.assertNotIn("The goal-writing recipe", system)

    def test_listing_disabled_skills_omitted(self):
        settings = {"skills": {"chat": {"goal-drafting": False}}}
        built = chat_engine.build_chat_messages(
            [], settings=settings, tool_specs=[_BOARD_SPEC])
        # Scope to the listing section: the board note itself names
        # goal-drafting in its skill gate, so a whole-message check
        # would pass even if the listing dropped it.
        listing = built[0]["content"].split("Skills available", 1)[1]
        self.assertNotIn("goal-drafting", listing)
        # The other built-in still lists.
        self.assertIn("working-with-the-board", listing)

    def test_listing_appears_after_board_note_and_before_guidance(self):
        with open(os.path.join(self._tmp, "AGENTS.md"), "w",
                  encoding="utf-8") as handle:
            handle.write("# Agents\n\nBe helpful.\n")
        settings = {"model": "test-model", "promptFiles": ["AGENTS.md"]}
        built = chat_engine.build_chat_messages(
            [], settings=settings, workspace=self._tmp,
            tool_specs=[_BOARD_SPEC])
        system = built[0]["content"]
        board_at = system.index(chat_engine.BOARD_GUIDANCE_NOTE)
        listing_at = system.index("Skills available")
        guidance_at = system.index("## Project guidance")
        self.assertLess(board_at, listing_at)
        self.assertLess(listing_at, guidance_at)


class ChatTurnSkillsListingTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self._tmp, ignore_errors=True)

    def test_listing_lines_match_the_shared_builder(self):
        # The injected block is exactly what the shared builder
        # returns for this workspace (no drift between the two).
        expected = skills_module.build_skill_listing(
            None, workspace=self._tmp)
        built = chat_engine.build_chat_messages([], workspace=self._tmp,
                                                tool_specs=[_BOARD_SPEC])
        self.assertIn(expected, built[0]["content"])


if __name__ == "__main__":
    unittest.main()
