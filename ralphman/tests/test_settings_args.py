#!/usr/bin/env python3
"""CLI-argument builder and review-pipeline resolver tests for the
RalphMan settings module.

Split out of the former ``ralphman/tests/test_settings.py``.

Run with:  python -m unittest ralphman.tests.test_settings_args -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "migrations"))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import settings as loop_settings  # noqa: E402


class BuildRalphArgsTest(unittest.TestCase):
    def test_defaults_build_expected_flags(self):
        args = loop_settings.build_ralph_args(loop_settings.default_settings())
        self.assertEqual(args, [
            "--base-url", "http://127.0.0.1:8080/v1",
            "--max-iterations", "100",
            "--max-steps", "250",
            "--progress-steps", "5",
            "--command-timeout", "120",
            "--max-output", "102400",
            "--max-tokens", "16384",
            "--context-window", "128000",
            "--poll-interval", "0.25",
            "--kill-grace-timeout", "5.0",
            "--taskkill-timeout", "10.0",
            "--max-write-size", "1000000",
            "--max-edit-hunks", "50",
            "--search-skip-dirs", ".git,__pycache__,node_modules,.ralph",
            "--search-context-lines", "5",
            "--search-max-matches", "20",
            "--search-line-max-chars", "500",
            "--code-tools-enabled", "true",
            "--code-tools-max-file-size", "1000000",
            "--code-outline-max-entries", "50",
            "--code-search-def-max-results", "20",
            "--code-search-def-max-bytes", "102400",
            "--code-search-node-max-results", "20",
            "--code-tools-dry-run-default", "false",
            "--code-edit-node-max-replacements", "50",
            "--interval", "1",
            "--verbose",
        ])

    def test_empty_model_omits_the_flag(self):
        settings = loop_settings.default_settings()
        settings["model"] = ""
        args = loop_settings.build_ralph_args(settings)
        self.assertNotIn("--model", args)

    def test_model_flag_included_when_set(self):
        settings = loop_settings.default_settings()
        settings["model"] = "gpt-x"
        args = loop_settings.build_ralph_args(settings)
        self.assertIn("--model", args)
        self.assertEqual(args[args.index("--model") + 1], "gpt-x")

    def test_verbose_false_omits_the_flag(self):
        settings = loop_settings.default_settings()
        settings["verbose"] = False
        args = loop_settings.build_ralph_args(settings)
        self.assertNotIn("--verbose", args)

    def test_custom_values_flow_through(self):
        settings = loop_settings.default_settings()
        settings.update({"maxIterations": 5, "maxSteps": 6,
                         "progressSteps": 3, "commandTimeout": 30,
                         "maxOutput": 5000, "interval": 0.5})
        args = loop_settings.build_ralph_args(settings)
        self.assertEqual(args[args.index("--max-iterations") + 1], "5")
        self.assertEqual(args[args.index("--max-steps") + 1], "6")
        self.assertEqual(args[args.index("--progress-steps") + 1], "3")
        self.assertEqual(args[args.index("--command-timeout") + 1], "30")
        self.assertEqual(args[args.index("--max-output") + 1], "5000")
        self.assertEqual(args[args.index("--interval") + 1], "0.5")

    def test_new_tool_settings_flow_through(self):
        settings = loop_settings.default_settings()
        settings.update({
            "maxTokens": 4096,
            "contextWindow": 64000,
            "pollInterval": 0.5,
            "killGraceTimeout": 2.0,
            "taskkillTimeout": 3.0,
            "maxWriteSize": 2048,
            "maxEditHunks": 7,
        })
        args = loop_settings.build_ralph_args(settings)
        self.assertEqual(args[args.index("--max-tokens") + 1], "4096")
        self.assertEqual(args[args.index("--context-window") + 1], "64000")
        self.assertEqual(args[args.index("--poll-interval") + 1], "0.5")
        self.assertEqual(args[args.index("--kill-grace-timeout") + 1], "2.0")
        self.assertEqual(args[args.index("--taskkill-timeout") + 1], "3.0")
        self.assertEqual(args[args.index("--max-write-size") + 1], "2048")
        self.assertEqual(args[args.index("--max-edit-hunks") + 1], "7")

    def test_search_settings_flow_through(self):
        settings = loop_settings.default_settings()
        settings.update({
            "searchSkipDirs": [".git", "build"],
            "searchContextLines": 3,
            "searchMaxMatches": 50,
            "searchLineMaxChars": 200,
        })
        args = loop_settings.build_ralph_args(settings)
        self.assertEqual(args[args.index("--search-skip-dirs") + 1],
                         ".git,build")
        self.assertEqual(args[args.index("--search-context-lines") + 1], "3")
        self.assertEqual(args[args.index("--search-max-matches") + 1], "50")
        self.assertEqual(args[args.index("--search-line-max-chars") + 1],
                         "200")

    def test_code_tools_settings_flow_through(self):
        settings = loop_settings.default_settings()
        settings.update({
            "codeToolsEnabled": False,
            "codeToolsMaxFileSize": 4096,
            "codeOutlineMaxEntries": 10,
            "codeSearchDefMaxResults": 5,
            "codeSearchDefMaxBytes": 2048,
            "codeSearchNodeMaxResults": 7,
            "codeToolsDryRunDefault": True,
            "codeEditNodeMaxReplacements": 3,
        })
        args = loop_settings.build_ralph_args(settings)
        self.assertEqual(args[args.index("--code-tools-enabled") + 1],
                         "false")
        self.assertEqual(args[args.index("--code-tools-max-file-size") + 1],
                         "4096")
        self.assertEqual(args[args.index("--code-outline-max-entries") + 1],
                         "10")
        self.assertEqual(args[args.index("--code-search-def-max-results") + 1],
                         "5")
        self.assertEqual(args[args.index("--code-search-def-max-bytes") + 1],
                         "2048")
        self.assertEqual(args[args.index("--code-search-node-max-results") + 1],
                         "7")
        self.assertEqual(args[args.index("--code-tools-dry-run-default") + 1],
                         "true")
        self.assertEqual(
            args[args.index("--code-edit-node-max-replacements") + 1], "3")


class ResolveReviewPipelineTest(unittest.TestCase):
    """The resolver is layered-ready but global-only for now."""

    def test_returns_the_global_layer(self):
        settings = loop_settings.default_settings()
        resolved = loop_settings.resolve_review_pipeline(settings)
        self.assertEqual(resolved, settings["reviewPipeline"])

    def test_feature_argument_is_accepted_but_ignored(self):
        settings = loop_settings.default_settings()
        self.assertEqual(
            loop_settings.resolve_review_pipeline(settings, feature="f1"),
            settings["reviewPipeline"])

    def test_missing_key_yields_empty_list(self):
        self.assertEqual(loop_settings.resolve_review_pipeline({}), [])

    def test_result_is_a_fresh_normalised_copy(self):
        settings = loop_settings.default_settings()
        resolved = loop_settings.resolve_review_pipeline(settings)
        resolved[0]["name"] = "mutated"
        self.assertNotEqual(settings["reviewPipeline"][0]["name"], "mutated")

    def test_malformed_pipeline_raises(self):
        with self.assertRaises(ValueError):
            loop_settings.resolve_review_pipeline(
                {"reviewPipeline": [{"name": "x"}]})


if __name__ == "__main__":
    unittest.main()
