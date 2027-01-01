#!/usr/bin/env python3
"""The chat system message carries the subagent note.

``build_chat_messages`` appends ``SUBAGENT_NOTE`` when the offered tool
specs include the subagent spawn tool (same append pattern as
``COMPACT_TOOL_NOTE`` and ``BOARD_GUIDANCE_NOTE``), so the note rides
on every system message even when ``chatSystemPrompt`` is
user-configured. The classifier's trimmed-history path (no tool specs)
and registries without the subagent tool (loops) get no note.

Also pins the spawn tool's description contract: the description
describes what the parent observes (the batch runs, the turn resumes
with the digests) and never claims the runs execute concurrently -
``ralphman/subagent/worker.py`` executes the queue one job at a time,
so "concurrently" is an over-promise.

Run with:  python -m unittest ralphman.tests.chat_engine.test_chat_engine_subagent_note -v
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
from tools.subagent.specs import TOOL_SPEC_SUBAGENT  # noqa: E402

#: The subagent spawn tool's spec and non-subagent tool specs, built
#: the same way as registry specs so the nudge builder can read them.
_SUBAGENT_SPEC = {"function": {"name": "subagent"}}
_NONSUBAGENT_SPECS = [
    {"function": {"name": "run_command"}},
    {"function": {"name": "read_file"}},
]


class BuildChatMessagesSubagentNoteTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self._tmp, ignore_errors=True)

    def test_note_present_when_specs_include_the_subagent_tool(self):
        built = chat_engine.build_chat_messages([], tool_specs=[
            _NONSUBAGENT_SPECS[0], _SUBAGENT_SPEC])
        self.assertIn(chat_engine.SUBAGENT_NOTE, built[0]["content"])

    def test_note_present_with_the_full_chat_registry(self):
        # The chat registry offers the subagent tool, so a real turn's
        # system message carries the note.
        built = chat_engine.build_chat_messages([], tool_specs=CHAT_TOOL_SPECS)
        self.assertIn(chat_engine.SUBAGENT_NOTE, built[0]["content"])

    def test_note_absent_when_tool_specs_is_none(self):
        # The classifier's trimmed-history path passes no tool specs.
        built = chat_engine.build_chat_messages([])
        self.assertNotIn(chat_engine.SUBAGENT_NOTE,
                         built[0]["content"])

    def test_note_absent_when_specs_carry_only_non_subagent_tools(self):
        built = chat_engine.build_chat_messages([], tool_specs=_NONSUBAGENT_SPECS)
        self.assertNotIn(chat_engine.SUBAGENT_NOTE,
                         built[0]["content"])

    def test_note_appears_after_board_note_and_before_guidance_section(self):
        # Ordering in the assembled system string: compact note, then
        # the tool-precedence nudge, then the board note, then the
        # subagent note, then the project-guidance section.
        with open(os.path.join(self._tmp, "AGENTS.md"), "w",
                  encoding="utf-8") as handle:
            handle.write("# Agents\n\nBe helpful.\n")
        settings = dict(SETTINGS, promptFiles=["AGENTS.md"])
        built = chat_engine.build_chat_messages(
            [], settings=settings, workspace=self._tmp,
            tool_specs=[{"function": {"name": "goal_list"}},
                        {"function": {"name": "subagent"}},
                        {"function": {"name": "run_command"}}])
        system = built[0]["content"]
        compact_at = system.index(chat_engine.COMPACT_TOOL_NOTE)
        nudge_at = system.index("Tool precedence")
        board_at = system.index(chat_engine.BOARD_GUIDANCE_NOTE)
        subagent_at = system.index(chat_engine.SUBAGENT_NOTE)
        guidance_at = system.index("## Project guidance")
        self.assertLess(compact_at, nudge_at)
        self.assertLess(nudge_at, board_at)
        self.assertLess(board_at, subagent_at)
        self.assertLess(subagent_at, guidance_at)


class NoteContentTest(unittest.TestCase):
    """The note carries purpose, the routing trigger, the park
    mechanic, and the skill gate; the tier tests and brief formula
    live in the subagent-delegation skill.
    """

    def test_note_states_the_purpose(self):
        # The subagent's value proposition: its own run, its own
        # context window, and the right kind of work (medium-sized,
        # self-contained, outcome a report or bounded change).
        note = chat_engine.SUBAGENT_NOTE
        self.assertIn("own context window", note)
        self.assertIn("medium-sized, self-contained work", note)
        self.assertIn("report or", note)

    def test_note_flags_the_routing_decision(self):
        # The note only makes the model notice the decision exists;
        # the tests for each tier live in the skill.
        note = chat_engine.SUBAGENT_NOTE
        self.assertIn("inline", note)
        self.assertIn("subagent", note)
        self.assertIn("board", note)
        self.assertIn("real decision", note)

    def test_note_states_the_park_pauses_not_ends_mechanic(self):
        # Park PAUSES the turn; the model should expect a result
        # from the subagent following the spawn call.
        note = chat_engine.SUBAGENT_NOTE
        self.assertIn("parks the turn", note)
        self.assertIn("PAUSES", note)
        self.assertIn("does not end it", note)
        self.assertIn("resumes", note)

    def test_note_requires_the_skill_before_any_spawn(self):
        # The gate mirrors the board note's formulation: strict
        # requirement, names the skill, points at read_skill.
        note = chat_engine.SUBAGENT_NOTE
        self.assertIn("Strict requirement", note)
        self.assertIn("subagent-delegation", note)
        self.assertIn("read_skill", note)

    def test_note_does_not_restate_the_playbook(self):
        # The tier tests, the brief formula, and the anti-patterns
        # belong to the skill; the note must not duplicate them.
        note = chat_engine.SUBAGENT_NOTE
        self.assertNotIn("## Task", note)
        self.assertNotIn("acceptance criteria", note)


class SpawnDescriptionTest(unittest.TestCase):
    """The spawn tool's description is the contract: it describes
    what the parent observes and never claims concurrency.
    """

    def _description(self):
        return TOOL_SPEC_SUBAGENT["function"]["description"]

    def test_description_no_longer_claims_concurrency(self):
        # ``ralphman/subagent/worker.py`` executes the queue one job
        # at a time; "concurrently" is an over-promise, and
        # sequential-vs-concurrent is an implementation detail the
        # model should not be reasoning about at all.
        description = self._description().lower()
        for fragment in ("concurrent", "sequential"):
            self.assertNotIn(fragment, description)

    def test_description_keeps_the_batch_guidance(self):
        # The batch guidance is useful and true (how the parent
        # expresses independence); it must survive.
        description = self._description()
        self.assertIn("one call per", description)
        self.assertIn("batch several calls in one message", description)

    def test_description_states_the_park_resume_expectation(self):
        # The mechanic is present at the point of contact too: the
        # batch runs, digests are appended against the calls, and
        # the conversation resumes.
        description = self._description()
        self.assertIn("parks the conversation", description)
        self.assertIn("PAUSES the turn", description)
        self.assertIn("digest", description)
        self.assertIn("resumes", description)


class ChatTurnSubagentNoteTest(ChatEngineTestCase):
    def test_turn_system_message_carries_the_subagent_note(self):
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
        self.assertIn(chat_engine.SUBAGENT_NOTE, system)


if __name__ == "__main__":
    unittest.main()
