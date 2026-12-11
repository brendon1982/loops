"""Unit tests for the `search_file` tool."""

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.search_file import search_file


class SearchFileTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.workspace = Path(self.temp.name)
        (self.workspace / "sample.txt").write_text(
            "alpha\n"
            "beta\n"
            "gamma\n"
            "needle here\n"
            "epsilon\n"
            "zeta\n"
            "eta\n"
            "theta\n"
            "needle again\n"
            "iota\n",
            encoding="utf-8",
        )

    def tearDown(self):
        self.temp.cleanup()

    def test_literal_match_returns_line_plus_context(self):
        result = search_file("needle here", self.workspace, "sample.txt")
        self.assertIn("path: sample.txt", result)
        self.assertIn("matches: 1 of 1", result)
        self.assertIn("4: needle here", result)
        # default context is 5 lines before and after
        self.assertIn("1: alpha", result)
        self.assertIn("9: needle again", result)

    def test_literal_is_not_regex(self):
        # `.` is a literal dot here, not "any character"
        (self.workspace / "dots.txt").write_text("a.b\naxb\n", encoding="utf-8")
        result = search_file("a.b", self.workspace, "dots.txt")
        self.assertIn("1: a.b", result)
        self.assertIn("matches: 1 of 1", result)
        # `axb` may appear as context, but must not be reported as a match.
        self.assertEqual(result.count("2: axb"), 1)

    def test_regex_match(self):
        result = search_file(r"need\w+", self.workspace, "sample.txt", regex=True)
        self.assertIn("matches: 2 of 2", result)
        self.assertIn("4: needle here", result)
        self.assertIn("9: needle again", result)

    def test_invalid_regex_returns_error_string(self):
        result = search_file("[unclosed", self.workspace, "sample.txt", regex=True)
        self.assertTrue(result.startswith("error: invalid regex:"))

    def test_context_lines_controls_window(self):
        result = search_file(
            "needle here", self.workspace, "sample.txt", context_lines=1
        )
        self.assertIn("3: gamma", result)
        self.assertIn("5: epsilon", result)
        self.assertNotIn("1: alpha", result)

    def test_overlapping_windows_merge(self):
        # Two matches 3 lines apart with context 5 must not print lines twice.
        (self.workspace / "close.txt").write_text(
            "hit\nb\nc\nd\nhit\ne\nf\ng\nh\ni\nj\nk\nl\nm\nn\no\n",
            encoding="utf-8",
        )
        result = search_file("hit", self.workspace, "close.txt", context_lines=5)
        self.assertEqual(result.count("1: hit"), 1)
        self.assertEqual(result.count("5: hit"), 1)
        # Each context line appears exactly once.
        self.assertEqual(result.count("2: b"), 1)
        self.assertEqual(result.count("4: d"), 1)

    def test_max_matches_truncates_and_header_reports_total(self):
        result = search_file("needle", self.workspace, "sample.txt", max_matches=1)
        self.assertIn("matches: 1 of 2 (truncated)", result)
        self.assertIn("4: needle here", result)
        # The second match must not be reported; its line may only appear
        # as context of the first window.
        self.assertEqual(result.count("9: needle again"), 1)

    def test_directory_recursion_finds_matches_across_files(self):
        sub = self.workspace / "sub"
        sub.mkdir()
        (sub / "other.txt").write_text("haystack\nneedle in sub\n", encoding="utf-8")
        result = search_file("needle", self.workspace)
        self.assertIn("path: sample.txt", result)
        self.assertIn("path: sub" + os.sep + "other.txt", result)
        self.assertIn("2: needle in sub", result)

    def test_directory_recursion_skips_heavy_dirs(self):
        skip = self.workspace / "__pycache__"
        skip.mkdir()
        (skip / "junk.txt").write_text("needle\n", encoding="utf-8")
        result = search_file("needle", self.workspace, ".")
        self.assertNotIn("__pycache__", result)
        self.assertIn("path: sample.txt", result)

    def test_binary_files_are_skipped(self):
        (self.workspace / "blob.bin").write_bytes(b"\x00\x01needle\x00")
        result = search_file("needle", self.workspace)
        self.assertNotIn("blob.bin", result)

    def test_path_escaping_workspace_is_rejected(self):
        result = search_file("needle", self.workspace, "../outside.txt")
        self.assertIn("error: path escapes the workspace", result)

    def test_missing_path_is_rejected(self):
        result = search_file("needle", self.workspace, "nope.txt")
        self.assertIn("error: no such file or directory", result)

    def test_empty_result_message(self):
        result = search_file("zzz-not-present", self.workspace, "sample.txt")
        self.assertIn("no matches", result)

    def test_empty_pattern_is_rejected(self):
        self.assertIn("error", search_file("", self.workspace))

    def test_invalid_parameters(self):
        self.assertIn("error", search_file("x", self.workspace, "sample.txt", max_matches=0))
        self.assertIn("error", search_file("x", self.workspace, "sample.txt", context_lines=-1))


if __name__ == "__main__":
    unittest.main()