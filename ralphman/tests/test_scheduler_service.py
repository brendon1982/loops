#!/usr/bin/env python3
"""Unit tests for ``scheduler_service.resolve_loop_instructions``.

The resolution order is the single point where the loop's instruction
text is decided: workspace DB ``loop_config`` row -> global
``loopPrompt`` setting -> ``shared.prompts.DEFAULT_PROMPT``. A later
workspace-settings layer slots in as ``workspace ?? global ?? default``
without touching the engine, so the fallbacks are tested explicitly.

Run with:  python -m unittest ralphman.tests.test_scheduler_service -v
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "migrations"))

try:
    from ralphman import migrations  # noqa: F401  (registers the schemas)
except ImportError:  # running with ralphman/ itself on sys.path
    import migrations

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import board_migrations  # noqa: E402,F401  (registers the schemas)
import scheduler_service  # noqa: E402

from shared.prompts import DEFAULT_PROMPT  # noqa: E402

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", ".."))
from tools.test_db import inspect_connect  # noqa: E402


class ResolveLoopInstructionsTest(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-sched-test-")
        self.board_path = os.path.join(self.tmpdir, "board.db")

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _make_board(self, prompt: str = None) -> None:
        """Create a migrated board DB, optionally writing the prompt row."""
        conn = inspect_connect(self.board_path)
        try:
            board_migrations.BOARD_SCHEMA.migrate(conn)
            if prompt is not None:
                conn.execute(
                    "INSERT INTO loop_config (id, prompt, updated) "
                    "VALUES (1, ?, 0.0)", (prompt,))
            conn.commit()
        finally:
            conn.close()

    def test_workspace_db_row_wins(self):
        self._make_board(prompt="Workspace instructions.")
        self.assertEqual(
            scheduler_service.resolve_loop_instructions(self.board_path),
            "Workspace instructions.")

    def test_current_db_row_wins(self):
        # A DB row holding the current default (it mentions the code
        # tools) is current, not stale: the resolver returns it as-is.
        self._make_board(prompt=DEFAULT_PROMPT)
        self.assertEqual(
            scheduler_service.resolve_loop_instructions(self.board_path),
            DEFAULT_PROMPT)

    def test_blank_db_row_falls_through_to_settings(self):
        self._make_board(prompt="   ")
        # The blank DB row must not win; the global setting does.
        self.assertEqual(
            scheduler_service.resolve_loop_instructions(self.board_path),
            self._global_loop_prompt())

    def test_missing_table_falls_through_to_settings(self):
        # A database without the loop_config table (e.g. an old board
        # file) must not fail the loop; it falls through.
        conn = inspect_connect(self.board_path)
        try:
            conn.execute("CREATE TABLE unrelated (x INTEGER)")
            conn.commit()
        finally:
            conn.close()
        self.assertEqual(
            scheduler_service.resolve_loop_instructions(self.board_path),
            self._global_loop_prompt())

    def test_missing_file_falls_through_to_settings(self):
        self.assertEqual(
            scheduler_service.resolve_loop_instructions(
                os.path.join(self.tmpdir, "nope", "board.db")),
            self._global_loop_prompt())

    def test_settings_layer_used_when_db_unavailable(self):
        # Patch the settings layer to return a value; with no usable
        # board DB the settings value must win over the default.
        import chat_api

        real_get_settings = chat_api.get_settings
        chat_api.get_settings = lambda: {"loopPrompt": "Global setting."}
        try:
            self.assertEqual(
                scheduler_service.resolve_loop_instructions(
                    os.path.join(self.tmpdir, "nope", "board.db")),
                "Global setting.")
        finally:
            chat_api.get_settings = real_get_settings

    def test_default_prompt_when_everything_is_empty(self):
        # With the settings layer blank, the engine default wins.
        import chat_api

        real_get_settings = chat_api.get_settings
        chat_api.get_settings = lambda: {"loopPrompt": "  "}
        try:
            self.assertEqual(
                scheduler_service.resolve_loop_instructions(
                    os.path.join(self.tmpdir, "nope", "board.db")),
                DEFAULT_PROMPT)
        finally:
            chat_api.get_settings = real_get_settings

    def _global_loop_prompt(self) -> str:
        """The global ``loopPrompt`` setting as the resolver sees it."""
        import chat_api
        return str(chat_api.get_settings().get("loopPrompt") or "").strip()


if __name__ == "__main__":
    unittest.main()
