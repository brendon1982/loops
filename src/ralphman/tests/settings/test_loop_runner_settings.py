#!/usr/bin/env python3
"""The scheduler's loop Settings builder: settings-store dict -> loop
``Settings`` mapping, with focus on the compact summary cap.

``scheduler_service.loop_runner._build_loop_settings`` maps the
settings-store dict (``chat_api.get_settings``) onto the v2 loop's
``Settings`` dataclass. These tests replace ``paths.settings_store``
with a store pinned at a temp file (never the real
``ralphman/data/``), write the settings file through the real
``SettingsStore``, and assert the cap round-trips into the loop
Settings — default and non-default.

Run with:  python -m unittest ralphman.tests.settings.test_loop_runner_settings -v
"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))
sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..", "migrations"))

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from ralphman.tests.paths_snapshot import PathsSnapshotMixin  # noqa: E402

import ralphman.paths  # noqa: E402
paths = ralphman.paths  # noqa: F811
import ralphman.settings as loop_settings  # noqa: E402
settings = ralphman.settings  # noqa: F811


class LoopSettingsBuilderTests(PathsSnapshotMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        # The builder reads settings only through
        # ``chat_api.get_settings()`` -> ``paths.get_settings_store()``,
        # which honours a replaced ``paths.settings_store`` (documented
        # contract); no paths reconfiguration or store construction is
        # needed, so the real data dir is never touched. The snapshot
        # mixin restores ``settings_store`` (and every other mutable
        # paths attribute) afterwards.
        self.settings_path = os.path.join(self.tmp.name, "settings.json")
        paths.settings_store = loop_settings.SettingsStore(
            path=self.settings_path)

    def _write_settings(self, **overrides):
        store = loop_settings.SettingsStore(path=self.settings_path)
        store.save(dict(loop_settings.default_settings(), **overrides))

    def _build(self):
        from ralphman.scheduler_service.loop_runner import _build_loop_settings
        return _build_loop_settings()

    def test_compact_summary_cap_defaults_to_8000(self):
        # The settings store's default merges in: the loop Settings
        # carries the tool module's default cap.
        self._write_settings()
        settings = self._build()
        self.assertEqual(settings.compact_summary_max_chars, 8000)

    def test_non_default_cap_round_trips_into_loop_settings(self):
        self._write_settings(compactSummaryMaxChars=12000)
        settings = self._build()
        self.assertEqual(settings.compact_summary_max_chars, 12000)

    def test_api_key_reads_only_ralph_api_key(self):
        """Only ``RALPH_API_KEY`` is read; empty when unset."""
        from unittest import mock
        self._write_settings()
        with mock.patch.dict(os.environ, {"RALPH_API_KEY": "env-key"},
                             clear=True):
            self.assertEqual(self._build().api_key, "env-key")
        with mock.patch.dict(os.environ, clear=True):
            self.assertEqual(self._build().api_key, "")
        # Provider-specific key vars set in the environment are
        # ignored: the old fallbacks are gone.
        with mock.patch.dict(os.environ,
                             {"OPENAI_API_KEY": "openai-key",
                              "ANTHROPIC_API_KEY": "anthropic-key"},
                             clear=True):
            self.assertEqual(self._build().api_key, "")


if __name__ == "__main__":
    unittest.main()
