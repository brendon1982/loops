"""Total-char ceiling tests for board/feature tool results.

``boardToolMaxChars`` caps the TOTAL rendered result of every
board/feature tool call: an over-long result is hedge-truncated — the
head AND the tail are kept, the middle is omitted behind an explicit
marker line (post-render, at the dispatch choke point in
``tools/core/dispatch.py``). Results at or under the ceiling are
byte-identical to the uncapped behavior; a ``None`` setting disables
the ceiling entirely.
"""

from ralphman.testing import bootstrap  # noqa: F401
import unittest

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from tools.core.board_dispatch import truncate_board_result  # noqa: E402
from tools.support.db_template import (  # noqa: E402
    BoardToolTemplateMixin,
    ShellDetectionMixin,
)
from tools.chat_support.chat_registry import execute_tool  # noqa: E402

#: A ceiling comfortably above the one-card rendering (the
#: under-ceiling case must be provably untouched) and below a
#: many-row rendering (the over-ceiling case).
_BIG_CEILING = 20000
#: The row cap for the over-ceiling case: the tool's own MAX_LIST_LIMIT
#: (200 rows), each rendering with a multi-hundred-char title, keeps
#: the uncapped result far over the ceiling.
_MANY_ROWS = 200


def _fid(store):
    """Create a feature and return its id (every card needs a parent)."""
    return store.create_feature("Feature")["id"]


def _marker(omitted, max_chars):
    """The truncation marker for ``omitted`` chars at a ``max_chars`` cap."""
    return "\n... truncated: %d chars omitted (boardToolMaxChars=%d) ...\n" % (
        omitted, max_chars)


class TruncateBoardResultTests(unittest.TestCase):
    """The helper's contract, independent of any dispatch."""

    def test_under_ceiling_is_unchanged(self):
        self.assertEqual(truncate_board_result("abc", 10), "abc")
        self.assertEqual(truncate_board_result("abcde", 5), "abcde")

    def test_over_ceiling_keeps_head_and_tail_with_marker(self):
        result = "abcdefghij" * 12  # 120 chars, no newlines
        out = truncate_board_result(result, 100)
        # Placeholder marker (3-digit omitted, 120 chars) is 61
        # chars; budget is (100 - 61) // 2 = 19 per side. One line,
        # no seam: head 19 (the seam search window excludes the
        # boundary char) + final marker 60 + tail 20 = 99 <= 100.
        # (The tail budget is taken from the placeholder length, so
        # the tail starts one char before the nominal budget point.)
        self.assertEqual(out,
                         result[:19] + _marker(82, 100) + result[101:])
        self.assertLessEqual(len(out), 100)
        self.assertLessEqual(len(out), 100)

    def test_whole_line_seams_honored(self):
        # 17-char lines ("lineNNN\n" + "y" * 9), 20 lines = 340
        # chars; a 200-char ceiling leaves a 62-char marker, so the
        # budget is (200 - 62) // 2 = 69 per side. The head budget
        # lands just after a line END (head = 3 whole lines + 8
        # chars of line 3 = 59; the seam search window excludes the
        # boundary char); the tail budget extends to a line START —
        # just after the newline ending line 016, so the tail is 9
        # y-chars + 3 whole lines = 60. Total is 59 + 62 + 60 = 181
        # <= 200.
        result = "".join("line%03d\n" % i + "y" * 9 for i in range(20))
        out = truncate_board_result(result, 200)
        line = lambda i: "line%03d\n" % i + "y" * 9  # noqa: E731
        expected = (line(0) + line(1) + line(2) + line(3)[:8]
                    + _marker(221, 200)
                    + line(16)[8:] + line(17) + line(18) + line(19))
        self.assertEqual(out, expected)
        self.assertLessEqual(len(out), 200)

    def test_no_newline_beyond_budget_falls_back_to_char_cut(self):
        # Cap 66, marker 59 chars -> budget 3 per side. The first
        # newline sits at index 66, beyond the head budget: no whole
        # line fits, so the head falls back to a raw char cut ("abc").
        result = "abc" + "e" * 63 + "\n" + "zzz"  # 70 chars
        out = truncate_board_result(result, 66)
        self.assertEqual(out, "abc" + _marker(64, 66) + "zzz")
        self.assertLessEqual(len(out), 66)

    def test_giant_single_line_falls_back_to_char_cut(self):
        # One line with no newline anywhere: both seams fall back to
        # a raw char cut at the budget.
        out = truncate_board_result("a" * 1500, 1000)
        # Placeholder marker is 62 chars -> budget 468 per side;
        # head 468 + marker 62 + tail 468 = 998 <= 1000 (no newline
        # exists, so no seam adjustment applies), 564 omitted.
        self.assertEqual(out.count("\n"), 2)  # only the marker's own
        self.assertEqual(out, "a" * 468 + _marker(564, 1000)
                         + "a" * 468)
        self.assertLessEqual(len(out), 1000)

    def test_none_ceiling_or_none_result_passes_through(self):
        self.assertEqual(truncate_board_result("abc", None), "abc")
        self.assertIsNone(truncate_board_result(None, 10))


class BoardResultCeilingTests(BoardToolTemplateMixin, ShellDetectionMixin,
                              unittest.TestCase):
    """Dispatch-level coverage through the chat registry."""

    def dispatch(self, name, arguments, max_board_tool_chars=None):
        return execute_tool(
            name,
            arguments,
            workspace=self.workspace,
            shell=self.shell,
            shell_kind=self.kind,
            timeout=30,
            max_output=8000,
            board_path=self.board_path,
            max_board_tool_chars=max_board_tool_chars,
        )

    def _seed_card(self):
        self.store.create_card("Alpha", feature_id=_fid(self.store))

    def _seed_big_rows(self, count=_MANY_ROWS):
        """Seed ``count`` rows whose rendered line is ~1000 chars."""
        feature_id = _fid(self.store)
        for index in range(count):
            self.store.create_card(
                "Card %03d %s" % (index, "x" * 900),
                feature_id=feature_id)

    def test_over_ceiling_result_keeps_head_and_tail(self):
        self._seed_big_rows()
        uncapped = self.dispatch("goal_list", {"limit": _MANY_ROWS})
        self.assertGreater(len(uncapped.result), _BIG_CEILING)
        capped = self.dispatch("goal_list", {"limit": _MANY_ROWS},
                               max_board_tool_chars=_BIG_CEILING)
        # The total rendered result never exceeds the ceiling.
        self.assertLessEqual(len(capped.result), _BIG_CEILING)
        # The marker names the omitted count and the setting.
        self.assertIn("chars omitted (boardToolMaxChars=%d)" % _BIG_CEILING,
                      capped.result)
        # The head half survives: the first rendered line is intact
        # (the head cut lands on a newline boundary).
        self.assertTrue(capped.result.startswith("backlog"))
        # The tail half survives too: the newest seeded row is in
        # the tail, which tail-truncation alone would have dropped.
        self.assertIn("Card 199", capped.result)
        # The omitted count is consistent: uncapped length minus
        # the retained head+tail equals the marker's claimed count.
        marker_at = capped.result.index("... truncated:") - 1
        marker_end = capped.result.index(
            "\n", marker_at + 1) + 1  # the marker's trailing newline
        tail_len = len(capped.result) - marker_end
        claimed = int(capped.result.split("truncated: ")[1].split(" ")[0])
        self.assertEqual(len(uncapped.result) - marker_at - tail_len, claimed)

    def test_under_ceiling_result_is_unchanged(self):
        self._seed_card()
        result = self.dispatch("goal_list", {},
                               max_board_tool_chars=_BIG_CEILING)
        # A one-card board renders well under the ceiling; the result
        # carries no marker and dispatches unchanged.
        self.assertNotIn("truncated", result.result)
        self.assertIn("Alpha", result.result)

    def test_none_setting_keeps_no_ceiling(self):
        self._seed_big_rows()
        with_ceiling = self.dispatch("goal_list", {"limit": _MANY_ROWS},
                                     max_board_tool_chars=_BIG_CEILING)
        without = self.dispatch("goal_list", {"limit": _MANY_ROWS})
        # Same call, ceiling on vs. unset: only the capped run carries
        # the marker; the uncapped result is the full rendering.
        self.assertIn("omitted", with_ceiling.result)
        self.assertNotIn("omitted", without.result)
        self.assertGreater(len(without.result), _BIG_CEILING)

    def test_feature_tool_result_is_capped_too(self):
        # The ceiling covers the FEATURE dispatch table as well (the
        # same single choke point in the board branch of dispatch).
        # One big feature forces the rendering over the ceiling so
        # both sides of the hedge are exercised: ``feature_list``
        # renders the title per line, so the bulk rides the title.
        long_title = "F" * 25000
        self.store.create_feature(long_title)
        uncapped = self.dispatch("feature_list", {})
        self.assertGreater(len(uncapped.result), _BIG_CEILING)
        capped = self.dispatch("feature_list", {},
                               max_board_tool_chars=_BIG_CEILING)
        self.assertIn("chars omitted (boardToolMaxChars=%d)" % _BIG_CEILING,
                      capped.result)
        # Single giant line: the raw-char fallback applies, and the
        # total still respects the ceiling.
        self.assertLessEqual(len(capped.result), _BIG_CEILING)
