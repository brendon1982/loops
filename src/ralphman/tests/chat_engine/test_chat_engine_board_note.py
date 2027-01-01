#!/usr/bin/env python3
"""The chat system message carries the board-usage guidance note.

``build_chat_messages`` appends ``BOARD_GUIDANCE_NOTE`` after the
tool-precedence nudge (same append pattern as ``COMPACT_TOOL_NOTE``)
when the offered tool specs include a board tool, so the guidance
rides on every system message even when ``chatSystemPrompt`` is
user-configured. The classifier's trimmed-history path (no tool
specs) and registries without board tools get no note.

Run with:  python -m unittest ralphman.tests.chat_engine.test_chat_engine_board_note -v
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
from chat_engine_helpers import (  # noqa: E402
    SETTINGS,
    ChatEngineTestCase,
    fake_chat_fn,
)
from tools.chat_support.chat_registry import TOOLS as CHAT_TOOL_SPECS  # noqa: E402
#: A board tool's spec (any chat-registry board tool will do) and
#: non-board tool specs, built the same way as registry specs so the
#: nudge builder can read their sections.
_BOARD_SPEC = {"function": {"name": "goal_list"}}
_NONBOARD_SPECS = [
    {"function": {"name": "run_command"}},
    {"function": {"name": "read_file"}},
]


class BuildChatMessagesBoardNoteTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self._tmp, ignore_errors=True)

    def test_note_present_when_specs_include_a_board_tool(self):
        built = chat_engine.build_chat_messages([], tool_specs=[
            _NONBOARD_SPECS[0], _BOARD_SPEC])
        self.assertIn(chat_engine.BOARD_GUIDANCE_NOTE, built[0]["content"])

    def test_note_present_with_the_full_chat_registry(self):
        # The chat registry offers board tools, so a real turn's system
        # message carries the note.
        built = chat_engine.build_chat_messages([], tool_specs=CHAT_TOOL_SPECS)
        self.assertIn(chat_engine.BOARD_GUIDANCE_NOTE, built[0]["content"])

    def test_note_absent_when_tool_specs_is_none(self):
        # The classifier's trimmed-history path passes no tool specs.
        built = chat_engine.build_chat_messages([])
        self.assertNotIn(chat_engine.BOARD_GUIDANCE_NOTE,
                         built[0]["content"])

    def test_note_absent_when_specs_carry_only_non_board_tools(self):
        built = chat_engine.build_chat_messages([], tool_specs=_NONBOARD_SPECS)
        self.assertNotIn(chat_engine.BOARD_GUIDANCE_NOTE,
                         built[0]["content"])

    def test_note_appears_after_nudge_and_before_guidance_section(self):
        # Ordering in the assembled system string: compact note, then
        # the tool-precedence nudge, then the board note, then the
        # project-guidance section.
        with open(os.path.join(self._tmp, "AGENTS.md"), "w",
                  encoding="utf-8") as handle:
            handle.write("# Agents\n\nBe helpful.\n")
        settings = dict(SETTINGS, promptFiles=["AGENTS.md"])
        built = chat_engine.build_chat_messages(
            [], settings=settings, workspace=self._tmp,
            tool_specs=[{"function": {"name": "goal_list"}},
                        {"function": {"name": "run_command"}}])
        system = built[0]["content"]
        compact_at = system.index(chat_engine.COMPACT_TOOL_NOTE)
        nudge_at = system.index("Tool precedence")
        board_at = system.index(chat_engine.BOARD_GUIDANCE_NOTE)
        guidance_at = system.index("## Project guidance")
        self.assertLess(compact_at, nudge_at)
        self.assertLess(nudge_at, board_at)
        self.assertLess(board_at, guidance_at)


class NoteContentTest(unittest.TestCase):
    """The note carries purpose and the skill gate; everything else
    lives at its natural point of contact.

    The note was rewritten as a clean statement of the board's purpose
    (Ralph loops triggered through the board, features grouping them,
    the scheduler executing todo cards, the model as author/supervisor)
    plus a strict requirement to load both board skills before any
    board action. Board mechanics live in the working-with-the-board
    skill, goal-card writing in goal-drafting, watch pause semantics
    and the re-arm guidance in the watch tools' descriptions. These
    assertions pin the split so neither side drifts back.
    """

    def test_note_states_the_purpose(self):
        # The board exists to run big/long-running work through Ralph
        # loops triggered by goal cards, grouped into features,
        # executed by the scheduler; the model decomposes and
        # supervises rather than executes.
        note = chat_engine.BOARD_GUIDANCE_NOTE
        self.assertIn("Ralph loop", note)
        self.assertIn("grouped into "
                      "features", note)
        self.assertIn("scheduler", note)
        # The pickup claim must carry both conjuncts: todo alone does
        # not schedule a goal under a non-running feature.
        self.assertIn("todo goals of running features", note)
        self.assertIn("you never execute board work yourself", note)

    def test_note_requires_both_skills_before_any_board_action(self):
        # The gate covers every board action, not just card creation,
        # and names both skills so the model knows what to load.
        note = chat_engine.BOARD_GUIDANCE_NOTE
        self.assertIn("Strict requirement", note)
        self.assertIn("goal-drafting", note)
        self.assertIn("working-with-the-board", note)
        self.assertIn("read_skill", note)

    def test_note_no_longer_carries_the_mechanics(self):
        # Mechanics moved to the skill (board mechanics, watch
        # parking, link/branch facts) and the watch tools'
        # descriptions (pause semantics, re-arm guidance); each
        # fragment must be absent from the note.
        note = chat_engine.BOARD_GUIDANCE_NOTE
        for fragment in ("goal_stop", "parks the turn",
                         "predecessor FEATURE completes",
                         "shared branch", "Never poll"):
            self.assertNotIn(fragment, note)

    def test_note_uses_feature_and_goal_vocabulary_only(self):
        # The user-facing vocabulary is features and goals; "card"
        # is internal jargon (storage tables) and must not leak into
        # the prompt.
        self.assertNotIn("card", chat_engine.BOARD_GUIDANCE_NOTE.lower())



class ChatTurnBoardNoteTest(ChatEngineTestCase):
    def test_turn_system_message_carries_the_board_note(self):
        # ``run_chat_turn`` passes the chat registry's specs on every
        # turn, so a real turn's system message carries the note -
        # even with a user-configured prompt.
        settings = dict(SETTINGS, chatSystemPrompt="You are a pirate.")
        chat_fn, calls = fake_chat_fn([{"content": "ok"}])
        self._turn(chat_fn, settings=settings)
        system = calls["messages"][0]["content"]
        # The configured prompt still leads, inside the base section's
        # tags.
        self.assertTrue(system.startswith("<base>\nYou are a pirate."))
        self.assertIn(chat_engine.BOARD_GUIDANCE_NOTE, system)


if __name__ == "__main__":
    unittest.main()
