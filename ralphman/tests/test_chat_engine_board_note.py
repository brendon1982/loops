#!/usr/bin/env python3
"""The chat system message carries the board-usage guidance note.

``build_chat_messages`` appends ``BOARD_GUIDANCE_NOTE`` after the
tool-precedence nudge (same append pattern as ``COMPACT_TOOL_NOTE``)
when the offered tool specs include a board tool, so the guidance
rides on every system message even when ``chatSystemPrompt`` is
user-configured. The classifier's trimmed-history path (no tool
specs) and registries without board tools get no note.

Run with:  python -m unittest ralphman.tests.test_chat_engine_board_note -v
"""

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Per-module guards (network + chat-store flush), installed below.
from shared import chat_store_guard, network_guard  # noqa: E402


def setUpModule():
    """Install both per-module guards (network + chat-store flush)."""
    network_guard.setUpModule()
    chat_store_guard.setUpModule()


def tearDownModule():
    """Uninstall both per-module guards; the store guard reports leaks."""
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()


import chat_engine  # noqa: E402
from chat_engine_helpers import (  # noqa: E402
    SETTINGS,
    ChatEngineTestCase,
    fake_chat_fn,
)
from tools.chat_registry import TOOLS as CHAT_TOOL_SPECS  # noqa: E402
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
    """The note carries mechanics only; playbooks live in the skill.

    The note was trimmed to the mechanics that prevent wrong actions
    (column ownership, watch parking, lifecycle facts) with a closing
    pointer at the skills. The authoring playbooks moved to the
    working-with-the-board skill; these assertions pin both halves of
    the split so neither side drifts back.
    """

    def test_note_states_the_feature_level_link_mechanics(self):
        # Feature-level depends_on gates the whole dependent feature
        # and the linked group shares one branch; both facts are
        # mechanics the model cannot infer from the tool specs.
        note = chat_engine.BOARD_GUIDANCE_NOTE
        self.assertIn("predecessor FEATURE completes", note)
        self.assertIn("shared branch", note)
        # The old card-only framing must not return.
        self.assertNotIn("links exist only between goals", note)

    def test_note_keeps_the_mechanics_keywords(self):
        note = chat_engine.BOARD_GUIDANCE_NOTE
        for keyword in ("columns", "goal_stop", "scheduler",
                        "parks the turn", "depends_on"):
            self.assertIn(keyword, note)

    def test_note_points_at_the_skill_for_playbooks(self):
        note = chat_engine.BOARD_GUIDANCE_NOTE
        self.assertIn("working-with-the-board", note)
        self.assertIn("read_skill", note)

    def test_note_no_longer_carries_the_playbooks(self):
        # Playbook fragments that moved to the skill; each must be
        # absent from the note.
        note = chat_engine.BOARD_GUIDANCE_NOTE
        for fragment in ("When composing a feature",
                         "write the goal body as a complete brief",
                         "reconcile", "feature/<feature-id>",
                         "board_query"):
            self.assertNotIn(fragment, note)


class ChatTurnBoardNoteTest(ChatEngineTestCase):
    def test_turn_system_message_carries_the_board_note(self):
        # ``run_chat_turn`` passes the chat registry's specs on every
        # turn, so a real turn's system message carries the note -
        # even with a user-configured prompt.
        settings = dict(SETTINGS, chatSystemPrompt="You are a pirate.")
        chat_fn, calls = fake_chat_fn([{"content": "ok"}])
        self._turn(chat_fn, settings=settings)
        system = calls["messages"][0]["content"]
        self.assertTrue(system.startswith("You are a pirate."))
        self.assertIn(chat_engine.BOARD_GUIDANCE_NOTE, system)


if __name__ == "__main__":
    unittest.main()
