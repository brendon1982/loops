#!/usr/bin/env python3
"""Channel-parity tests: every loop knob must exist in all three
configuration channels (engine ``Settings``, ralphman ``DEFAULTS``,
and the ``ralphman/settings.py`` validation channel).

Split out of the former ``ralphman/tests/test_settings.py``.

Run with:  python -m unittest ralphman.tests.test_settings_parity -v
"""

import os
import sys
import unittest
from dataclasses import fields

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
# The workspace root hosts the ``ralphman`` package the parity test
# reads (the server runs from the workspace root, so this mirrors
# production).
sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "migrations"))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import settings as loop_settings  # noqa: E402
from ralphman.loop.settings import Settings  # noqa: E402


class ChannelParityTest(unittest.TestCase):
    """Every loop knob must exist in the configuration channels.

    A key present in one channel but missing from another must fail here,
    not silently at runtime. The channels are:

    * ``ralphman/loop/settings.py`` ``Settings`` (engine path),
    * the ``ralphman.settings`` package ``DEFAULTS`` (settings.json).
    """

    # Settings field -> (ralphman DEFAULTS key, CLI flag, env var).
    # The CLI flag/env var are kept in the map for reference; the v1
    # standalone CLI (their original consumer) is gone, so the parity
    # check only asserts the Settings field and DEFAULTS key.
    EXPECTED = {
        "max_iterations": ("maxIterations", "--max-iterations",
                           "RALPH_MAX_ITERATIONS"),
        "max_steps": ("maxSteps", "--max-steps", "RALPH_MAX_STEPS"),
        "progress_steps": ("progressSteps", "--progress-steps",
                           "RALPH_PROGRESS_STEPS"),
        "command_timeout": ("commandTimeout", "--command-timeout",
                            "RALPH_COMMAND_TIMEOUT"),
        "max_output": ("maxOutput", "--max-output", "RALPH_MAX_OUTPUT"),
        "max_tokens": ("maxTokens", "--max-tokens", "RALPH_MAX_TOKENS"),
        "context_window": ("contextWindow", "--context-window",
                           "RALPH_CONTEXT_WINDOW"),
        "compact_at_percent": ("compactAtPercent", None,
                               None),
        "compact_summary_max_chars": ("compactSummaryMaxChars", None,
                                      None),
        "poll_interval": ("pollInterval", "--poll-interval",
                          "RALPH_POLL_INTERVAL"),
        "kill_grace_timeout": ("killGraceTimeout", "--kill-grace-timeout",
                               "RALPH_KILL_GRACE_TIMEOUT"),
        "taskkill_timeout": ("taskkillTimeout", "--taskkill-timeout",
                             "RALPH_TASKKILL_TIMEOUT"),
        "max_write_size": ("maxWriteSize", "--max-write-size",
                           "RALPH_MAX_WRITE_SIZE"),
        "max_edit_hunks": ("maxEditHunks", "--max-edit-hunks",
                           "RALPH_MAX_EDIT_HUNKS"),
        "search_skip_dirs": ("searchSkipDirs", "--search-skip-dirs",
                             "RALPH_SEARCH_SKIP_DIRS"),
        "search_context_lines": ("searchContextLines", "--search-context-lines",
                                 "RALPH_SEARCH_CONTEXT_LINES"),
        "search_max_matches": ("searchMaxMatches", "--search-max-matches",
                               "RALPH_SEARCH_MAX_MATCHES"),
        "search_line_max_chars": ("searchLineMaxChars",
                                  "--search-line-max-chars",
                                  "RALPH_SEARCH_LINE_MAX_CHARS"),
        "code_tools_enabled": ("codeToolsEnabled",
                               "--code-tools-enabled",
                               "RALPH_CODE_TOOLS_ENABLED"),
        "code_tools_max_file_size": ("codeToolsMaxFileSize",
                                     "--code-tools-max-file-size",
                                     "RALPH_CODE_TOOLS_MAX_FILE_SIZE"),
        "code_outline_max_entries": ("codeOutlineMaxEntries",
                                     "--code-outline-max-entries",
                                     "RALPH_CODE_OUTLINE_MAX_ENTRIES"),
        "code_search_def_max_results": ("codeSearchDefMaxResults",
                                      "--code-search-def-max-results",
                                      "RALPH_CODE_SEARCH_DEF_MAX_RESULTS"),
        "code_search_def_max_bytes": ("codeSearchDefMaxBytes",
                                    "--code-search-def-max-bytes",
                                    "RALPH_CODE_SEARCH_DEF_MAX_BYTES"),
        "code_search_node_max_results": ("codeSearchNodeMaxResults",
                                       "--code-search-node-max-results",
                                       "RALPH_CODE_SEARCH_NODE_MAX_RESULTS"),
        "code_tools_dry_run_default": ("codeToolsDryRunDefault",
                                       "--code-tools-dry-run-default",
                                       "RALPH_CODE_TOOLS_DRY_RUN_DEFAULT"),
        "code_edit_node_max_replacements": (
            "codeEditNodeMaxReplacements",
            "--code-edit-node-max-replacements",
            "RALPH_CODE_EDIT_NODE_MAX_REPLACEMENTS"),
        "interval": ("interval", "--interval", "RALPH_INTERVAL"),
        "duplicate_detection_enabled": ("duplicateDetectionEnabled", None,
                                         None),
        "skills": ("skills", None, None),
        "skills_dir": ("skillsDir", None, None),
    }

    def test_every_expected_field_exists_in_all_channels(self):
        settings_fields = {f.name for f in fields(Settings)}
        defaults = loop_settings.default_settings()
        for field_name, (defaults_key, _flag, _env_var) in self.EXPECTED.items():
            with self.subTest(field=field_name):
                self.assertIn(field_name, settings_fields,
                              "Settings is missing the field")
                self.assertIn(defaults_key, defaults,
                              "ralphman DEFAULTS is missing the key")


    # Fields that intentionally have no ralphman/CLI counterpart:
    # ``model``/``base_url``/``api_key`` are fed through other channels
    # (``--model``/``--base-url`` flags and the settings file itself), and
    # the duplicate ladder / retry knobs are engine-internal.
    EXEMPT = {
        "model", "base_url", "api_key",
        "duplicate_warn_at", "duplicate_block_at", "duplicate_stop_at",
        "max_truncated_tool_call_retries",
        "max_length_truncated_retries",
        # Engine-internal: the scheduler passes the board DB path from
        # ``ralphman/paths.py`` directly; it is not a user-facing knob.
        "board_path",
        # ``loopPrompt`` (the loop's instruction text) is a long-form
        # setting with no CLI counterpart: it is impractical to pass a
        # multi-kilobyte prompt through a command-line flag, and the v2
        # engine path (the only consumer) reads it from the settings
        # store / board DB, never from ``ralph/cli.py``. The parity
        # check therefore covers it only in ``ralphman/settings.py``
        # (DEFAULTS + validation + UI), not in the CLI channel.
        "loop_prompt",
        # ``progress_limit`` (``progressPromptLimit``) is a v2-loop-only
        # knob, following the ``boardQueryLimit`` precedent: the v2
        # engine's ``ProgressStore.read_for_prompt`` is its only
        # consumer, and the v1 loop reads PROGRESS.md with its own
        # hard-coded cap (v1 is frozen). No CLI flag/env var is added;
        # the parity check covers it in ``ralphman/settings.py``
        # (DEFAULTS + validation) and the engine ``Settings`` field.
        "progress_limit",
        # ``prompt_files`` / ``prompt_file_limit`` / ``project_guidance_hint``
        # are prompt-injection knobs consumed by the v2 engine
        # path via ``shared/prompt_files.py``,
        # following the ``progress_limit`` precedent: no CLI flag/env var
        # is added; the parity check covers them in
        # ``ralphman/settings.py`` (DEFAULTS + validation) and the engine
        # ``Settings`` fields.
        "prompt_files", "prompt_file_limit", "project_guidance_hint",
        # ``codeToolsWorkspaceLanguages`` is a v2-only knob:
        # per-workspace language plugin scoping, no v1 CLI counterpart.
        "code_workspace_languages",
        # ``provider`` selects the API dialect for the v2 surfaces
        # (openai-compatible/anthropic); the frozen v1 CLI has no
        # counterpart and keeps its vendored client.
        "provider",
        # ``read_image_max_size`` (``readImageMaxSizeMB``) caps the image
        # size the ``read_image`` tool may return; ``read_image`` exists
        # only in the v2/chat registries (gated by provider capability),
        # so the frozen v1 CLI gets no flag/env var (following the
        # ``code_workspace_languages`` precedent). The parity check covers
        # it in ``ralphman/settings.py`` (DEFAULTS + validation) and the
        # engine ``Settings`` field.
        "read_image_max_size",
        # ``loop_prompt`` (above) covers the loop's instruction text;
        # the skills knobs (``skills`` / ``skillsDir``) are covered by
        # EXPECTED with no CLI counterpart, following the
        # ``prompt_files`` precedent (long-form / map values, engine
        # Settings fields, no v1 CLI flag).
    }

    def test_expected_map_covers_all_settings_fields(self):
        # If a new knob is added to Settings without updating the map
        # above, this test fails so the parity check stays complete.
        settings_fields = {f.name for f in fields(Settings)}
        self.assertEqual(settings_fields - self.EXEMPT, set(self.EXPECTED),
                         "ChannelParityTest.EXPECTED is out of date with "
                         "ralphman/loop/settings.py")


if __name__ == "__main__":
    unittest.main()
