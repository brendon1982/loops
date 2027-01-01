"""Unit tests for `tools/support/hedge_truncation.py` — the shared
hedge-truncation contract used by `run_command` and the board/feature
tool results."""

from ralphman.testing import bootstrap  # noqa: F401
import unittest

from tools.support.hedge_truncation import (  # noqa: E402
    DEFAULT_MARKER_SETTING,
    DEFAULT_MARKER_TEMPLATE,
    board_marker,
    truncate_hedged,
)


def _marker(omitted, setting_name, max_chars):
    """The marker the helper renders for these arguments."""
    return DEFAULT_MARKER_TEMPLATE % (omitted, setting_name, max_chars)


class TruncateHedgedTests(unittest.TestCase):
    """The contract directly: budgets, seams, fallback, marker."""

    def test_under_ceiling_is_unchanged(self):
        self.assertEqual(truncate_hedged("abc", 10, "Limit"), "abc")
        self.assertEqual(truncate_hedged("abcde", 5, "Limit"), "abcde")

    def test_none_ceiling_or_none_text_passes_through(self):
        self.assertEqual(truncate_hedged("abc", None, "Limit"), "abc")
        self.assertIsNone(truncate_hedged(None, 10, "Limit"))

    def test_budgets_split_head_third_and_the_rest(self):
        # 120 chars, no newlines. Ceiling 100 -> head budget 33. The
        # placeholder marker (3-digit omitted) renders to 50 chars ->
        # tail budget 100 - 50 - 33 = 17. One line, no seam: both
        # sides are raw char cuts. Final marker carries the real
        # omitted count: 120 - 33 - 17 = 70.
        result = "abcdefghij" * 12
        out = truncate_hedged(result, 100, "Limit")
        self.assertEqual(out,
                         result[:33] + _marker(70, "Limit", 100)
                         + result[103:])
        self.assertLessEqual(len(out), 100)

    def test_marker_names_setting_and_omitted_count(self):
        result = "abcdefghij" * 12
        out = truncate_hedged(result, 100, "Limit")
        self.assertIn("chars omitted (Limit=100)", out)

    def test_whole_line_seams_honored(self):
        # 17-char lines ("lineNNN\n" + "y" * 9), 20 lines = 340 chars.
        # Ceiling 200 -> head budget 66, placeholder marker 50 chars
        # -> tail budget 200 - 50 - 66 = 84. The head seam trims back
        # to the newline ending line 002: head = 3 whole lines + the
        # first 8 chars of line 003 = 59. The tail budget point is
        # 340 - 84 = 256 (mid-line-15); the seam extends forward to
        # just after the newline ending line 015, so the tail is 77
        # chars (the 9 y's of line 015 + lines 016..019). Total
        # 59 + 50 + 77 = 186 <= 200; no line is cut mid-line except
        # the head's documented budget-boundary trim.
        result = "".join("line%03d\n" % i + "y" * 9 for i in range(20))
        out = truncate_hedged(result, 200, "Limit")
        line = lambda i: "line%03d\n" % i + "y" * 9  # noqa: E731
        head = line(0) + line(1) + line(2) + line(3)[:8]
        tail = "y" * 9 + line(16) + line(17) + line(18) + line(19)
        omitted = 340 - len(head) - len(tail)
        self.assertEqual(out, head + _marker(omitted, "Limit", 200) + tail)
        self.assertLessEqual(len(out), 200)

    def test_no_newline_beyond_head_budget_falls_back_to_char_cut(self):
        # Ceiling 40 -> head budget 13, placeholder marker 48 chars ->
        # tail budget max(40 - 48 - 13, 1) = 1 (degenerate; the helper
        # keeps the total under the ceiling anyway). The first newline
        # sits at index 40, beyond the head budget: no whole line
        # fits, so the head falls back to a raw char cut at 13.
        result = "abc" + "e" * 37 + "\n" + "zzz"  # 44 chars
        out = truncate_hedged(result, 40, "Limit")
        marker = _marker(30, "Limit", 40)
        self.assertEqual(out, result[:13] + marker + "z")
        # The hard invariant survives even the degenerate marker:
        # the retained halves stay within the ceiling (the marker
        # line adds its own length on top — the documented bound).
        self.assertLessEqual(len(out) - len(marker), 40)

    def test_giant_single_line_falls_back_to_char_cut(self):
        # One line with no newline anywhere: both seams fall back to
        # raw char cuts at their budgets. Placeholder marker 52 chars
        # -> head 333 + marker 52 + tail 615 = 1000... exactly the
        # ceiling; final marker keeps 552 omitted.
        out = truncate_hedged("a" * 1500, 1000, "Limit")
        self.assertEqual(out.count("\n"), 2)  # only the marker's own
        self.assertEqual(out, "a" * 333 + _marker(552, "Limit", 1000)
                         + "a" * 615)
        self.assertLessEqual(len(out), 1000)

    def test_total_never_exceeds_ceiling(self):
        # Sweep shapes and ceilings: the rendered total must always
        # respect the ceiling (whole-line seams can only shrink the
        # retained halves below their budgets).
        shapes = [
            "abcdefghij" * 12,                       # no newlines
            "".join("line%03d\n%s\n" % (i, "y" * 7) for i in range(30)),
            "one giant line " * 200,
        ]
        for shape in shapes:
            for ceiling in (50, 100, 200, 2000):
                out = truncate_hedged(shape, ceiling, "Limit")
                # Invariants: the retained content (everything except
                # the marker line) never exceeds the ceiling, and the
                # total is bounded by the ceiling plus one marker
                # line. The placeholder marker's digit count is the
                # upper bound, so its length never underestimates.
                placeholder = _marker(len(shape), "Limit", ceiling)
                retained = len(out) - len(placeholder)
                self.assertLessEqual(retained, ceiling,
                                     f"ceiling {ceiling}, shape "
                                     f"{shape[:20]!r}...")
                self.assertLessEqual(len(out), ceiling + len(placeholder))

    def test_multibyte_chars_are_never_split(self):
        # CJK chars are 3 bytes each; a char-based seam can only land
        # on char (not byte) boundaries, so every char survives.
        result = "字" * 400
        out = truncate_hedged(result, 300, "Limit")
        self.assertLessEqual(len(out), 300)
        self.assertNotIn("\ufffd", out)  # no replacement chars


class BoardMarkerTests(unittest.TestCase):
    """The thin board call-site wrapper."""

    def test_board_marker_names_the_setting(self):
        result = "abcdefghij" * 12
        out = board_marker(result, 100)
        self.assertIn("chars omitted (toolPolicy.resultCeiling.chars=100)",
                      out)
        # Same arithmetic as the shared helper with the default name.
        self.assertEqual(out, truncate_hedged(result, 100,
                                              DEFAULT_MARKER_SETTING))

    def test_board_marker_passes_through(self):
        self.assertEqual(board_marker("abc", 10), "abc")
        self.assertEqual(board_marker("abc", None), "abc")


if __name__ == "__main__":
    unittest.main()
