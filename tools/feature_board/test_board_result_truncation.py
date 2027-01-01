"""Total-char ceiling tests for board/feature tool results.

``boardToolMaxChars`` caps the TOTAL rendered result of every
board/feature tool call: an over-long result is cut to the ceiling and
an explicit truncation marker is appended (post-render, at the
dispatch choke point in ``tools/core/dispatch.py``). Results at or
under the ceiling are byte-identical to the uncapped behavior; a
``None`` setting disables the ceiling entirely.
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


class TruncateBoardResultTests(unittest.TestCase):
    """The helper's contract, independent of any dispatch."""

    def test_under_ceiling_is_unchanged(self):
        self.assertEqual(truncate_board_result("abc", 10), "abc")
        self.assertEqual(truncate_board_result("abcde", 5), "abcde")

    def test_over_ceiling_is_cut_with_marker(self):
        result = truncate_board_result("a" * 20, 10)
        self.assertEqual(result, "a" * 10
                         + "\n... truncated: result exceeds "
                           "boardToolMaxChars=10 (showing 10 chars)")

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
        """Seed ``count`` rows whose rendered line is ~1000 chars.

        Every line is a multiple of 100 chars and no line crosses the
        ceiling boundary, so the cut always lands mid-line: the two
        renders are byte-identical up to the cut point even though the
        row rendering carries wall-clock timestamps.
        """
        feature_id = _fid(self.store)
        for index in range(count):
            self.store.create_card(
                "Card %03d %s" % (index, "x" * 900),
                feature_id=feature_id)

    def test_over_ceiling_result_is_truncated_with_marker(self):
        self._seed_big_rows()
        uncapped = self.dispatch("goal_list", {"limit": _MANY_ROWS})
        self.assertGreater(len(uncapped.result), _BIG_CEILING)
        capped = self.dispatch("goal_list", {"limit": _MANY_ROWS},
                               max_board_tool_chars=_BIG_CEILING)
        self.assertIn(
            "\n... truncated: result exceeds boardToolMaxChars=%d "
            "(showing %d chars)" % (_BIG_CEILING, _BIG_CEILING),
            capped.result)
        # The retained body is the cut of a ~1000-char-per-line render:
        # exactly ``_BIG_CEILING`` chars plus the marker (the ceiling
        # plus the marker line, nothing more).
        self.assertEqual(len(capped.result),
                         _BIG_CEILING + len(
                             "\n... truncated: result exceeds "
                             "boardToolMaxChars=%d (showing %d chars)"
                             % (_BIG_CEILING, _BIG_CEILING)))
        # Every rendered line is a multiple of 100 chars, so the cut
        # lands mid-line: the first full line is intact.
        self.assertTrue(capped.result.startswith("backlog"))
        self.assertNotIn("Card 199", capped.result)  # the tail is cut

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
        self.assertIn("truncated", with_ceiling.result)
        self.assertNotIn("truncated", without.result)
        self.assertGreater(len(without.result), _BIG_CEILING)

    def test_feature_tool_result_is_capped_too(self):
        # The ceiling covers the FEATURE dispatch table as well (the
        # same single choke point in the board branch of dispatch).
        # One big feature forces the rendering over the ceiling so
        # both sides of the cut are exercised. ``feature_list`` renders
        # the title per line, so the bulk rides the title.
        long_title = "F" * 25000
        self.store.create_feature(long_title)
        uncapped = self.dispatch("feature_list", {})
        self.assertGreater(len(uncapped.result), _BIG_CEILING)
        capped = self.dispatch("feature_list", {},
                               max_board_tool_chars=_BIG_CEILING)
        self.assertIn(
            "truncated: result exceeds boardToolMaxChars=%d" % _BIG_CEILING,
            capped.result)
        self.assertLessEqual(len(capped.result),
                             _BIG_CEILING + 200)  # ceiling + marker only
