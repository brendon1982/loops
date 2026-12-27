"""Unit tests for the `search_file` tool."""

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.file_tools.search_file import (
    DEFAULT_MAX_BYTES,
    MAX_LINE_CHARS,
    search_file,
)


def _line_marker(length: int) -> str:
    return f"... [line truncated: {length} chars] ..."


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
        self.assertIn("error", search_file("x", self.workspace, "sample.txt", max_bytes=0))

    def _make_many_matches(self, count: int, line_len: int = 200):
        """Write `count` files each containing one long matching line."""
        for i in range(count):
            d = self.workspace / f"dir{i}"
            d.mkdir()
            (d / "f.txt").write_text(
                "x" * line_len + " needle " + "y" * line_len + "\n",
                encoding="utf-8",
            )

    def test_byte_budget_truncates_and_reports_true_totals(self):
        self._make_many_matches(10)
        result = search_file(
            "needle", self.workspace, max_bytes=500, context_lines=0
        )
        self.assertIn("output truncated at 500 bytes", result)
        # The marker reports the true totals so the model can narrow:
        # 10 matches in the 10 generated dirs are not shown.
        self.assertIn("10 more matches in 10 files not shown", result)
        # The result itself stays within the budget.
        self.assertLessEqual(len(result.encode("utf-8")), 500)
        # The generated dirs' sections are too big for this budget, so
        # none of them made it in.
        self.assertNotIn("path: dir", result)

    def test_byte_budget_truncates_midway_with_marker_totals(self):
        # Budget sized to fit sample.txt plus a few generated dirs.
        self._make_many_matches(10)
        result = search_file(
            "needle", self.workspace, max_bytes=1000, context_lines=0
        )
        self.assertIn("output truncated at 1000 bytes", result)
        self.assertIn("9 more matches in 9 files not shown", result)
        self.assertLessEqual(len(result.encode("utf-8")), 1000)
        shown = result.count("path: dir")
        self.assertGreater(shown, 0)
        self.assertLess(shown, 10)

    def test_byte_budget_truncation_when_first_section_exceeds_budget(self):
        # A budget too small for even the first section: the result is
        # only the truncation marker, reporting the true totals.
        (self.workspace / "big.txt").write_text(
            "x" * 500 + " needle " + "y" * 500 + "\n", encoding="utf-8"
        )
        result = search_file(
            "needle", self.workspace, "big.txt", max_bytes=50, context_lines=0
        )
        self.assertTrue(result.startswith("... [output truncated at 50 bytes"))
        self.assertIn("1 more matches in 1 files not shown", result)

    def test_under_budget_result_is_returned_in_full(self):
        result = search_file("needle", self.workspace, "sample.txt")
        self.assertNotIn("truncated at", result)
        self.assertIn("4: needle here", result)
        self.assertIn("9: needle again", result)
        self.assertIn("matches: 2 of 2", result)

    def test_explicit_max_bytes_overrides_default(self):
        self._make_many_matches(10)
        # A tiny explicit budget truncates even though the module default
        # would allow more.
        tight = search_file(
            "needle", self.workspace, max_bytes=300, context_lines=0
        )
        self.assertIn("output truncated at 300 bytes", tight)
        # A generous explicit budget returns everything.
        loose = search_file(
            "needle", self.workspace, max_bytes=1_000_000, context_lines=0
        )
        self.assertNotIn("truncated", loose)
        self.assertEqual(loose.count("path: dir"), 10)

    def test_default_max_bytes_used_when_no_setting_supplied(self):
        # No max_bytes and no default_max_bytes: the module default applies.
        self._make_many_matches(100)
        result = search_file("needle", self.workspace, context_lines=0)
        self.assertLessEqual(len(result.encode("utf-8")), DEFAULT_MAX_BYTES)
        self.assertIn("output truncated at", result)

    def test_default_max_bytes_setting_raises_budget_without_ceiling(self):
        # A larger `max_output` setting (threaded in as default_max_bytes)
        # raises the budget proportionally: no hidden ceiling.
        self._make_many_matches(10)
        small = search_file(
            "needle", self.workspace, default_max_bytes=500, context_lines=0
        )
        big = search_file(
            "needle", self.workspace, default_max_bytes=1_000_000,
            context_lines=0,
        )
        self.assertIn("output truncated at 500 bytes", small)
        self.assertNotIn("truncated", big)
        self.assertEqual(big.count("path: dir"), 10)

    def test_explicit_max_bytes_wins_over_default_max_bytes(self):
        self._make_many_matches(10)
        result = search_file(
            "needle", self.workspace, max_bytes=300,
            default_max_bytes=1_000_000, context_lines=0,
        )
        self.assertIn("output truncated at 300 bytes", result)

    def _make_long_line_file(self, length: int = 1103031):
        """Write a file with one very long matching line plus short lines."""
        head = "x" * (length // 2)
        tail = "y" * (length - len(head) - len(" needle "))
        content = (
            "before\n"
            "after\n"
            f"{head} needle {tail}\n"
            "last\n"
        )
        (self.workspace / "long.txt").write_text(content, encoding="utf-8")
        return length

    def test_long_line_is_centered_truncated_with_head_marker_tail(self):
        length = self._make_long_line_file()
        result = search_file("needle", self.workspace, "long.txt", context_lines=0)
        marker = _line_marker(length)
        self.assertIn(marker, result)
        # Head and tail portions survive, joined by the marker.
        head = "x" * (MAX_LINE_CHARS // 3)
        tail = "y" * (MAX_LINE_CHARS // 3)
        self.assertIn(f"3: {head}{marker}{tail}", result)
        # The full line content is not present.
        self.assertNotIn("x" * (MAX_LINE_CHARS // 3 + 1), result)
        self.assertNotIn("y" * (MAX_LINE_CHARS // 3 + 1), result)

    def test_short_lines_are_returned_untouched(self):
        self._make_long_line_file()
        result = search_file("needle", self.workspace, "long.txt", context_lines=2)
        self.assertIn("1: before", result)
        self.assertIn("2: after", result)
        self.assertIn("4: last", result)
        # Only the long line itself is truncated.
        self.assertEqual(result.count("line truncated"), 1)

    def test_context_lines_around_long_match_are_truncated_too(self):
        # A long line adjacent to the match must be truncated as context.
        length = self._make_long_line_file()
        (self.workspace / "long.txt").write_text(
            "needle\n" + "z" * length + "\n", encoding="utf-8"
        )
        result = search_file("needle", self.workspace, "long.txt", context_lines=1)
        self.assertIn(_line_marker(length), result)
        self.assertIn("1: needle", result)
        self.assertNotIn("z" * (MAX_LINE_CHARS // 3 + 1), result)

    def test_truncation_marker_reports_true_line_length(self):
        # The marker names the line's true length, not the threshold.
        length = 123456
        self._make_long_line_file(length)
        result = search_file("needle", self.workspace, "long.txt", context_lines=0)
        self.assertIn(_line_marker(length), result)
        self.assertNotIn(_line_marker(MAX_LINE_CHARS), result)

    def test_custom_line_max_chars_truncates_at_configured_length(self):
        # A 300-char line is under the module default (500) but over a
        # custom threshold of 100: it must be truncated at 100.
        length = 300
        self._make_long_line_file(length)
        result = search_file(
            "needle", self.workspace, "long.txt", context_lines=0,
            line_max_chars=100,
        )
        self.assertIn(_line_marker(length), result)
        head = "x" * (100 // 3)
        tail = "y" * (100 // 3)
        self.assertIn(f"3: {head}{_line_marker(length)}{tail}", result)
        self.assertNotIn("x" * (100 // 3 + 1), result)

    def test_line_max_chars_below_minimum_is_rejected(self):
        result = search_file(
            "needle", self.workspace, "sample.txt", line_max_chars=49
        )
        self.assertIn("error", result)

    def test_custom_skip_dirs_excludes_those_directories(self):
        for name in ("build", "dist"):
            d = self.workspace / name
            d.mkdir()
            (d / "junk.txt").write_text("needle\n", encoding="utf-8")
        result = search_file(
            "needle", self.workspace, ".",
            skip_dirs=["build", "dist", "__pycache__", "node_modules", ".git"],
        )
        self.assertNotIn("build", result)
        self.assertNotIn("dist", result)
        self.assertIn("path: sample.txt", result)

    def test_empty_skip_dirs_searches_everything(self):
        d = self.workspace / "__pycache__"
        d.mkdir()
        (d / "junk.txt").write_text("needle\n", encoding="utf-8")
        result = search_file("needle", self.workspace, ".", skip_dirs=[])
        self.assertIn("__pycache__", result)

    def test_default_context_lines_used_when_model_omits_argument(self):
        # The model passes no context_lines; the setting default (1)
        # replaces the module constant (5).
        result = search_file(
            "needle here", self.workspace, "sample.txt",
            default_context_lines=1,
        )
        self.assertIn("3: gamma", result)
        self.assertIn("5: epsilon", result)
        self.assertNotIn("1: alpha", result)

    def test_default_max_matches_used_when_model_omits_argument(self):
        result = search_file(
            "needle", self.workspace, "sample.txt",
            default_max_matches=1,
        )
        self.assertIn("matches: 1 of 2 (truncated)", result)

    def test_per_call_arguments_win_over_settings_defaults(self):
        result = search_file(
            "needle", self.workspace, "sample.txt",
            context_lines=0, default_context_lines=5,
            max_matches=1, default_max_matches=2,
        )
        self.assertIn("matches: 1 of 2 (truncated)", result)
        self.assertNotIn("3: gamma", result)

    def test_matching_uses_full_line_not_truncated_printing(self):
        # A pattern occurring only in the truncated-away middle of a long
        # line still counts as a match (matching on the full line).
        length = 10000
        # (the "middle" string below documents the mid-line pattern shape)
        (self.workspace / "mid.txt").write_text(
            "HIDDEN" + "q" * (length - len("HIDDEN") - len("needle")) + "needle\n",
            encoding="utf-8",
        )
        result = search_file("needle", self.workspace, "mid.txt", context_lines=0)
        self.assertIn("matches: 1 of 1", result)
        self.assertIn(_line_marker(length), result)
        # The middle content is not printed.
        self.assertNotIn("HIDDEN" + "q" * (MAX_LINE_CHARS // 3 + 1), result)


if __name__ == "__main__":
    unittest.main()
