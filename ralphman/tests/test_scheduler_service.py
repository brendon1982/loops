#!/usr/bin/env python3
"""Unit tests for ``scheduler_service.resolve_loop_instructions``.

The resolution order is the single point where the loop's instruction
text is decided: global ``loopPrompt`` setting (the single source of
truth) -> ``shared.prompts.DEFAULT_PROMPT``. The former board-DB
``loop_config`` shadow layer was dropped, so a later workspace-settings
layer slots in as ``workspace ?? global ?? default`` without touching
the engine, and the fallbacks are tested explicitly.

Run with:  python -m unittest ralphman.tests.test_scheduler_service -v
"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import scheduler_service  # noqa: E402

from shared.prompts import DEFAULT_PROMPT  # noqa: E402


def _global_loop_prompt() -> str:
    """The global ``loopPrompt`` setting as the resolver sees it."""
    import chat_api
    return str(chat_api.get_settings().get("loopPrompt") or "").strip()


class ResolveLoopInstructionsTest(unittest.TestCase):
    def _resolve_with_settings(self, settings: dict) -> str:
        """Resolve with ``chat_api.get_settings`` patched to ``settings``."""
        import chat_api

        real_get_settings = chat_api.get_settings
        chat_api.get_settings = lambda: settings
        try:
            return scheduler_service.resolve_loop_instructions()
        finally:
            chat_api.get_settings = real_get_settings

    def test_settings_value_wins(self):
        self.assertEqual(
            self._resolve_with_settings({"loopPrompt": "Global setting."}),
            "Global setting.")

    def test_settings_value_is_stripped(self):
        # Surrounding whitespace is never part of the prompt text.
        self.assertEqual(
            self._resolve_with_settings({"loopPrompt": "  Padded.  "}),
            "Padded.")

    def test_blank_setting_falls_through_to_default(self):
        self.assertEqual(
            self._resolve_with_settings({"loopPrompt": "  "}),
            DEFAULT_PROMPT)

    def test_missing_setting_falls_through_to_default(self):
        # A settings dict without the key must not fail the loop.
        self.assertEqual(
            self._resolve_with_settings({}),
            DEFAULT_PROMPT)

    def test_failing_settings_lookup_falls_through_to_default(self):
        # The resolution must never fail the loop: a broken settings
        # layer resolves to the engine default instead of raising.
        import chat_api

        real_get_settings = chat_api.get_settings

        def boom():
            raise RuntimeError("settings store unavailable")

        chat_api.get_settings = boom
        try:
            self.assertEqual(
                scheduler_service.resolve_loop_instructions(),
                DEFAULT_PROMPT)
        finally:
            chat_api.get_settings = real_get_settings

    def test_board_path_is_ignored(self):
        # The former board_path parameter is kept for call-signature
        # compatibility only; a path (valid or not) never changes the
        # result now that the DB layer is gone.
        settings = {"loopPrompt": "Global setting."}
        import chat_api

        real_get_settings = chat_api.get_settings
        chat_api.get_settings = lambda: settings
        try:
            self.assertEqual(
                scheduler_service.resolve_loop_instructions(
                    os.path.join(os.path.dirname(__file__), "nope",
                                 "board.db")),
                "Global setting.")
        finally:
            chat_api.get_settings = real_get_settings

    def test_real_settings_are_used(self):
        # The unpatched resolver returns whatever the real settings
        # layer holds (or the default when blank).
        self.assertEqual(
            scheduler_service.resolve_loop_instructions(),
            _global_loop_prompt() or DEFAULT_PROMPT)


if __name__ == "__main__":
    unittest.main()
