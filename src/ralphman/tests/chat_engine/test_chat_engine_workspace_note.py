#!/usr/bin/env python3
"""The chat system message carries the workspace-directory note.

``build_chat_messages`` appends the note stating the server's absolute
workspace directory after ``COMPACT_TOOL_NOTE`` (same append pattern
as the board note), so the model knows where it runs without a ``pwd``
probe. The explicit ``workspace`` parameter wins over the ``paths``
seam; an empty workspace yields no note.

Run with:  python -m unittest ralphman.tests.chat_engine.test_chat_engine_workspace_note -v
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
from chat_engine_helpers import SETTINGS, fake_chat_fn, ChatEngineTestCase  # noqa: E402


class BuildChatMessagesWorkspaceNoteTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self._tmp, ignore_errors=True)

    def test_note_states_the_absolute_workspace_directory(self):
        built = chat_engine.build_chat_messages(
            [], settings=SETTINGS, workspace=self._tmp)
        system = built[0]["content"]
        self.assertIn("workspace directory", system)
        self.assertIn(os.path.abspath(self._tmp), system)

    def test_note_follows_the_compact_tool_note(self):
        # Ordering in the assembled system string: compact note first,
        # then the workspace-directory note.
        built = chat_engine.build_chat_messages(
            [], settings=SETTINGS, workspace=self._tmp)
        system = built[0]["content"]
        self.assertLess(system.index(chat_engine.COMPACT_TOOL_NOTE),
                        system.index("workspace directory"))

    def test_note_absent_when_workspace_is_empty(self):
        built = chat_engine.build_chat_messages([], settings=SETTINGS,
                                                workspace="")
        self.assertNotIn("workspace directory", built[0]["content"])

    def test_build_workspace_note_resolves_relative_to_absolute(self):
        relative = os.path.relpath(self._tmp, os.getcwd())
        note = chat_engine.build_workspace_note(relative)
        self.assertIn(os.path.abspath(self._tmp), note)

    def test_build_workspace_note_none_when_nothing_resolves(self):
        # An explicit empty workspace (and an unresolvable paths module)
        # means no note at all.
        self.assertIsNone(chat_engine.build_workspace_note(""))


class ChatTurnWorkspaceNoteTest(ChatEngineTestCase):
    def test_turn_system_message_carries_the_workspace_note(self):
        # ``run_chat_turn`` flows the workspace through to the built
        # system message, so a real turn's model call sees the absolute
        # workspace directory (the harness passes its throwaway workspace).
        chat_fn, calls = fake_chat_fn([{"content": "ok"}])
        self._turn(chat_fn)
        system = calls["messages"][0]["content"]
        self.assertIn(os.path.abspath(self.tmpdir), system)


if __name__ == "__main__":
    unittest.main()
