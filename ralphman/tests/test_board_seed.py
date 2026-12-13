#!/usr/bin/env python3
"""loop_config prompt seeding tests for the Kanban board storage
abstraction (ralphman/board package).

Split out of the former ``test_board.py`` (goal: split by feature).

Run with:  python -m unittest ralphman.tests.test_board_seed -v
"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "migrations"))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from tools.test_db import inspect_connect  # noqa: E402

# Import the migrations package the same way board.py does, so both refer
# to the same module object (and the same schema registry). Importing the
# package also imports board_migrations, registering its schemas.
try:
    from ralphman import migrations
except ImportError:  # running with ralphman/ itself on sys.path
    import migrations

import board_migrations  # noqa: E402,F401  (registers the schemas)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from db_template import BoardTemplateMixin  # noqa: E402
from board import BoardStore  # noqa: E402


class LoopConfigSeedTest(BoardTemplateMixin, unittest.TestCase):
    """The board DB always carries a seeded ``loop_config`` prompt row."""

    def open_store(self):
        # This class inspects the raw database; no store is opened.
        return None

    def _prompt_row(self):
        conn = inspect_connect(self.board_path)
        try:
            return conn.execute(
                "SELECT id, prompt FROM loop_config WHERE id = 1"
            ).fetchone()
        finally:
            conn.close()

    def _delete_prompt_row(self):
        """Remove the seeded loop_config row (the template carries one).

        The seeding tests need a board whose row is absent (or holds a
        specific value) before the store under test runs its seed; the
        pre-migrated template copy already has the default row, so the
        tests that exercise seeding start from a deleted row.
        """
        conn = inspect_connect(self.board_path)
        try:
            conn.execute("DELETE FROM loop_config WHERE id = 1")
            conn.commit()
        finally:
            conn.close()

    def test_new_store_seeds_the_prompt_row(self):
        # A store over a board with no loop_config row seeds it. The
        # template copy already carries a seeded row, so start from a
        # bare migrated database (the template minus its seed row).
        self._delete_prompt_row()
        BoardStore(self.board_path, loop_prompt="Workspace instructions.",
                   journal_mode="OFF")
        row = self._prompt_row()
        self.assertIsNotNone(row)
        self.assertEqual(row[0], 1)
        self.assertEqual(row[1], "Workspace instructions.")

    def test_seed_defaults_to_the_module_default_when_blank(self):
        # No loop_prompt argument and no settings store reachable: the
        # seed falls back to the loop's default prompt text, never empty.
        self._delete_prompt_row()
        BoardStore(self.board_path, journal_mode="OFF")
        row = self._prompt_row()
        self.assertIsNotNone(row)
        self.assertTrue(str(row[1]).strip())

    def test_existing_row_is_never_overwritten(self):
        self._delete_prompt_row()
        BoardStore(self.board_path, loop_prompt="First.",
                   journal_mode="OFF")
        BoardStore(self.board_path, loop_prompt="Second.",
                   journal_mode="OFF")
        row = self._prompt_row()
        self.assertEqual(row[1], "First.")

    def _set_prompt_row(self, prompt: str) -> None:
        conn = inspect_connect(self.board_path)
        try:
            conn.execute(
                "UPDATE loop_config SET prompt = ? WHERE id = 1", (prompt,))
            conn.commit()
        finally:
            conn.close()

    def test_legacy_default_row_is_replaced_on_seed(self):
        # A row still holding the verbatim original default is not
        # user-customised: reopening the board replaces it with the
        # current default.
        try:
            import settings as loop_settings
        except ImportError:
            import ralphman.settings as loop_settings
        legacy = loop_settings.LEGACY_LOOP_PROMPT.strip()
        self._delete_prompt_row()
        BoardStore(self.board_path, loop_prompt=legacy,
                   journal_mode="OFF")
        self.assertEqual(self._prompt_row()[1], legacy)
        # Reopen with an explicit current default: the stale row is
        # replaced by it.
        BoardStore(self.board_path, loop_prompt="Current default.",
                   journal_mode="OFF")
        row = self._prompt_row()
        self.assertEqual(row[1], "Current default.")

    def test_stale_six_tool_row_is_replaced_on_seed(self):
        # A row still holding a known-stale intermediate default (the
        # six-tool text, which predates the code tools) is not
        # user-customised: reopening the board replaces it with the
        # current default.
        try:
            import settings as loop_settings
        except ImportError:
            import ralphman.settings as loop_settings
        stale = next(
            text.strip()
            for text in loop_settings.STALE_LOOP_PROMPTS
            if "You have six tools" in text
        )
        self._delete_prompt_row()
        BoardStore(self.board_path, loop_prompt=stale,
                   journal_mode="OFF")
        self.assertEqual(self._prompt_row()[1], stale)
        # Reopen with an explicit current default: the stale row is
        # replaced by it.
        BoardStore(self.board_path, loop_prompt="Current default.",
                   journal_mode="OFF")
        row = self._prompt_row()
        self.assertEqual(row[1], "Current default.")

    def test_customised_row_is_never_replaced(self):
        # A row that differs from every known-stale default is
        # user-owned and must survive a reopen untouched.
        self._delete_prompt_row()
        BoardStore(self.board_path, loop_prompt="My own prompt.",
                   journal_mode="OFF")
        self._set_prompt_row("My own prompt.")
        BoardStore(self.board_path, journal_mode="OFF")
        self.assertEqual(self._prompt_row()[1], "My own prompt.")

    def test_custom_prompt_without_code_tools_is_never_replaced(self):
        # A custom prompt that merely omits the code tools is still
        # user prose: only verbatim known-stale defaults are replaced.
        self._delete_prompt_row()
        BoardStore(self.board_path, loop_prompt="Custom, no code tools.",
                   journal_mode="OFF")
        self._set_prompt_row("Custom, no code tools.")
        BoardStore(self.board_path, journal_mode="OFF")
        self.assertEqual(self._prompt_row()[1], "Custom, no code tools.")


if __name__ == "__main__":
    unittest.main()
