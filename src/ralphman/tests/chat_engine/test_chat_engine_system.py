#!/usr/bin/env python3
"""System-message and chat-context tests for the chat engine
(ralphman/chat_engine.py): prompt content rules, the chat title/id
context line, rename reflection, and the chat_rename tool wiring.

Split out of the former ``test_chat_engine.py`` (goal: split by area).
Shared fixtures live in ``chat_engine_helpers.py``.

Run with:  python -m unittest ralphman.tests.chat_engine.test_chat_engine_system -v
"""

import os
import sys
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
    TEST_POLL_INTERVAL,
    ChatEngineTestCase,
    fake_chat_fn,
)


class ChatEngineSystemMessageTest(ChatEngineTestCase):

    def test_default_system_prompt_names_no_specific_tools(self):
        # The tool list reaches the model through the API's tools
        # parameter, not the prompt: the default prompt must mention
        # tool *classes* but never specific tool names or counts
        # (enumerating names goes stale as the registry grows). The
        # only sanctioned exception is ``chat_rename`` (the rename
        # sentence); tool guidance rides on the registry-driven
        # tool-precedence nudge appended at prompt build time, never
        # in the default prompt text.
        prompt = chat_engine.CHAT_SYSTEM_PROMPT
        for name in ("goal_list", "goal_read", "goal_create",
                     "board_query", "board_search", "feature_create",
                     "code_outline", "code_symbol_at", "code_search_def",
                     "code_search_node", "code_edit_node",
                     "read_file", "write_file", "edit_file",
                     "search_file"):
            self.assertNotIn(name, prompt)
        self.assertIn("tools", prompt)
        # The rename sentence names chat_rename.
        self.assertIn("chat_rename", prompt)

    def test_default_system_prompt_carries_no_hardcoded_tool_guidance(self):
        # The default prompt keeps only its role text: the old
        # hardcoded tool-guidance paragraphs are gone and the
        # registry-driven nudge is the single source of tool guidance.
        prompt = chat_engine.CHAT_SYSTEM_PROMPT
        self.assertNotIn("Prefer the file tools over shell equivalents",
                         prompt)
        self.assertNotIn("Tree-sitter code tools", prompt)
        self.assertNotIn("grep/sed", prompt)
        self.assertNotIn("2-3 searches", prompt)
        self.assertNotIn("whole region", prompt)
        # The chat-specific parts stay: the tool inventory sentence and
        # the chat_rename note.
        self.assertIn("RalphMan chat", prompt)
        self.assertIn("shared task board", prompt)
        self.assertIn("current chat's title", prompt.lower())

    def test_default_prompt_is_single_sourced_from_settings_defaults(self):
        # ``defaults.py`` owns the default chat system prompt text; the
        # chat-engine constant is an alias of it (single source, goal:
        # consolidate the chat system prompt default).
        from ralphman.settings.defaults import DEFAULTS
        self.assertEqual(
            chat_engine.CHAT_SYSTEM_PROMPT,
            DEFAULTS["chatSystemPrompt"])

    def test_system_prompt_points_at_chat_rename(self):
        # The default prompt tells the agent the current chat's
        # title is in the system context and points at chat_rename.
        prompt = chat_engine.CHAT_SYSTEM_PROMPT
        self.assertIn("current chat's title", prompt.lower())
        self.assertIn("chat_rename", prompt)

    def test_system_message_contains_chat_title_and_id(self):
        # Every turn's system message carries the current chat's
        # title and id, resolved from the store, so the agent knows its
        # own name without any tool call.
        chat_fn, calls = fake_chat_fn([{"content": "ok"}])
        self._turn(chat_fn)
        system = calls["messages"][0]["content"]
        self.assertIn('Current chat: "Engine"', system)
        self.assertIn("id: %s" % self.chat["id"], system)

    def test_system_message_reflects_rename_from_previous_turn(self):
        # The title is resolved per turn: a rename in an earlier turn
        # shows up in the next turn's system message.
        chat_fn, _ = fake_chat_fn([{"content": "", "tool_calls": [{
            "id": "call1",
            "type": "function",
            "function": {"name": "chat_rename",
                         "arguments": '{"title": "Renamed Chat"}'},
        }]}, {"content": "done"}])
        self._turn(chat_fn)
        chat_fn2, calls2 = fake_chat_fn([{"content": "ok"}])
        self._turn(chat_fn2, text="second turn")
        system = calls2["messages"][0]["content"]
        self.assertIn('Current chat: "Renamed Chat"', system)

    def test_vanished_chat_omits_context_line_without_crashing(self):
        # When the title lookup fails (chat vanished mid-turn),
        # the injected line is omitted and the turn still runs.
        class VanishingStore:
            def __init__(self, inner):
                self._inner = inner

            def __getattr__(self, name):
                return getattr(self._inner, name)

            def get_chat(self, chat_id):
                raise RuntimeError("chat vanished")

        chat_fn, calls = fake_chat_fn([{"content": "ok"}])
        result = chat_engine.run_chat_turn(
            store=VanishingStore(self.store),
            chat_id=self.chat["id"],
            user_text="hello",
            settings=SETTINGS,
            workspace=self.tmpdir,
            shell=self.shell,
            shell_kind=self.shell_kind,
            command_timeout=30,
            max_output=102400,
            chat_fn=chat_fn,
            poll_interval=TEST_POLL_INTERVAL,
        )
        self.assertEqual(result["reply"], "ok")
        system = calls["messages"][0]["content"]
        self.assertNotIn("Current chat:", system)

    def test_chat_rename_tool_renames_the_current_chat(self):
        # The engine wires chat_id + the rename callable into every
        # execute_tool call, so a chat_rename tool call renames the chat
        # the turn is running in.
        responses = [
            {"content": "", "tool_calls": [{
                "id": "call1",
                "type": "function",
                "function": {"name": "chat_rename",
                             "arguments": '{"title": "SQLite WAL"}'},
            }]},
            {"content": "done"},
        ]
        chat_fn, _ = fake_chat_fn(responses)
        result = self._turn(chat_fn)
        self.assertEqual(result["reply"], "done")
        self.assertEqual(
            self.store.get_chat(self.chat["id"])["title"], "SQLite WAL")
        messages = self.store.list_messages(self.chat["id"])
        tool_message = [m for m in messages if m["role"] == "tool"][0]
        self.assertIn("SQLite WAL", tool_message["content"])
        self.assertNotIn("error", tool_message["content"])


class ChatEngineGuidanceSectionTest(ChatEngineTestCase):
    """The ``## Project guidance`` section on the system message.

    The section is built from the ``promptFiles`` / ``projectGuidanceHint``
    settings, appended after ``COMPACT_TOOL_NOTE`` (so it survives a
    user-configured ``chatSystemPrompt``), re-read every turn, and
    omitted entirely when no listed file exists.
    """

    def _write_agents(self, content="# Agents\n\nBe helpful.\n"):
        with open(os.path.join(self.tmpdir, "AGENTS.md"), "w",
                  encoding="utf-8") as handle:
            handle.write(content)

    def test_guidance_section_present_when_file_exists(self):
        self._write_agents()
        settings = dict(SETTINGS, promptFiles=["AGENTS.md"],
                        projectGuidanceHint="Follow the guidance below.")
        chat_fn, calls = fake_chat_fn([{"content": "ok"}])
        self._turn(chat_fn, settings=settings)
        system = calls["messages"][0]["content"]
        self.assertIn("## Project guidance", system)
        self.assertIn("Follow the guidance below.", system)
        self.assertIn('<AGENTS_md name="AGENTS.md">', system)
        self.assertIn("</AGENTS_md>", system)
        self.assertNotIn("### AGENTS.md", system)
        self.assertIn("Be helpful.", system)

    def test_guidance_section_absent_when_prompt_files_empty(self):
        self._write_agents()
        chat_fn, calls = fake_chat_fn([{"content": "ok"}])
        self._turn(chat_fn)
        system = calls["messages"][0]["content"]
        self.assertNotIn("## Project guidance", system)

    def test_guidance_section_absent_when_file_missing(self):
        # promptFiles names a file that does not exist in the workspace:
        # the whole section is omitted, not just the file.
        settings = dict(SETTINGS, promptFiles=["NOPE.md"])
        chat_fn, calls = fake_chat_fn([{"content": "ok"}])
        self._turn(chat_fn, settings=settings)
        system = calls["messages"][0]["content"]
        self.assertNotIn("## Project guidance", system)

    def test_guidance_section_follows_compact_note(self):
        # Ordering: base prompt, then COMPACT_TOOL_NOTE, then guidance.
        self._write_agents()
        settings = dict(SETTINGS, promptFiles=["AGENTS.md"])
        chat_fn, calls = fake_chat_fn([{"content": "ok"}])
        self._turn(chat_fn, settings=settings)
        system = calls["messages"][0]["content"]
        note_at = system.index(chat_engine.COMPACT_TOOL_NOTE)
        guidance_at = system.index("## Project guidance")
        self.assertLess(note_at, guidance_at)

    def test_guidance_section_survives_custom_chat_system_prompt(self):
        # A user-configured chatSystemPrompt replaces the default prompt
        # but the guidance section still rides along.
        self._write_agents()
        settings = dict(SETTINGS, chatSystemPrompt="Custom prompt body.",
                        promptFiles=["AGENTS.md"])
        chat_fn, calls = fake_chat_fn([{"content": "ok"}])
        self._turn(chat_fn, settings=settings)
        system = calls["messages"][0]["content"]
        self.assertIn("Custom prompt body.", system)
        self.assertIn("## Project guidance", system)
        self.assertIn('<AGENTS_md name="AGENTS.md">', system)

    def test_guidance_section_reread_every_turn(self):
        # Same freshness as the compact note: an edit between turns is
        # visible in the next turn's system message.
        self._write_agents("first version")
        settings = dict(SETTINGS, promptFiles=["AGENTS.md"])
        chat_fn, calls = fake_chat_fn([{"content": "ok"}])
        self._turn(chat_fn, settings=settings)
        self.assertIn("first version", calls["messages"][0]["content"])
        self._write_agents("second version")
        chat_fn2, calls2 = fake_chat_fn([{"content": "ok"}])
        self._turn(chat_fn2, text="second turn", settings=settings)
        system = calls2["messages"][0]["content"]
        self.assertIn("second version", system)
        self.assertNotIn("first version", system)


if __name__ == "__main__":
    unittest.main()
