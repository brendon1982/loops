#!/usr/bin/env python3
"""The chat system message carries the bulk-kill rule (PID-scoped cleanup).

``build_chat_messages`` appends ``BULK_KILL_NOTE`` to every system
message (same append pattern as ``COMPACT_TOOL_NOTE``), so the rule
holds even when ``chatSystemPrompt`` is user-configured. The note is
aliased from ``shared.prompts.BULK_KILL_RULE_TEXT`` — the single
source — and the loop prompt (``shared.prompts.DEFAULT_PROMPT``)
carries the same text inline. The drift tripwire below pins the
inline copy against the source so the two prompt surfaces cannot
diverge.

Run with:  python -m unittest ralphman.tests.chat_engine.test_chat_engine_bulk_kill_note -v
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
import ralphman.shared.prompts as shared_prompts  # noqa: E402


class BulkKillNoteAppendTest(unittest.TestCase):
    def test_note_rides_every_system_message(self):
        # Both the normal path and the classifier's trimmed-history
        # path (no tool specs) carry the note.
        for specs in (None, [{"function": {"name": "run_command"}}]):
            built = chat_engine.build_chat_messages([], tool_specs=specs)
            self.assertIn(chat_engine.BULK_KILL_NOTE,
                          built[0]["content"])

    def test_note_follows_the_compact_note(self):
        built = chat_engine.build_chat_messages([])
        system = built[0]["content"]
        self.assertLess(system.index(chat_engine.COMPACT_TOOL_NOTE),
                        system.index(chat_engine.BULK_KILL_NOTE))


class BulkKillRuleSourceTest(unittest.TestCase):
    """One source (``BULK_KILL_RULE_TEXT``), two prompt surfaces."""

    def test_chat_note_aliases_the_shared_source(self):
        self.assertEqual(chat_engine.BULK_KILL_NOTE,
                         shared_prompts.BULK_KILL_RULE_TEXT)

    def test_loop_prompt_carries_the_same_rule_inline(self):
        # The loop prompt states the rule inline (it is a bulleted
        # line inside DEFAULT_PROMPT's Rules block); extract that
        # bullet and compare against the shared source verbatim so
        # the two copies cannot drift.
        lines = shared_prompts.DEFAULT_PROMPT.splitlines()
        marker = shared_prompts.BULK_KILL_RULE_TEXT.splitlines()[0]
        start = lines.index(marker)
        inline = "\n".join(lines[start:start + len(
            shared_prompts.BULK_KILL_RULE_TEXT.splitlines())])
        self.assertEqual(inline, shared_prompts.BULK_KILL_RULE_TEXT)

    def test_rule_names_the_bulk_forms_and_the_pid_alternative(self):
        note = chat_engine.BULK_KILL_NOTE
        for form in ("taskkill /IM", "pkill", "killall",
                     "Stop-Process -Name"):
            self.assertIn(form, note)
        for form in ("kill <pid>", "taskkill /PID", "Stop-Process -Id"):
            self.assertIn(form, note)


if __name__ == "__main__":
    unittest.main()
