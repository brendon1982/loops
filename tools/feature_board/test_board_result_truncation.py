"""Total-char ceiling tests for tool results, at the policy seam.

The cross-tool result ceiling lives in the tool-policy chain
(``tools/core/tool_policy.py::ResultCeilingPolicy``): it caps the
TOTAL rendered result of EVERY tool call — board tools included — with
an over-long result hedge-truncated (head AND tail kept, the middle
omitted behind an explicit marker line; post-render, at the dispatch
choke point in ``tools/core/dispatch.py``). Results at or under the
ceiling are byte-identical to the uncapped behavior; a ``None``
ceiling (explicit per-tool opt-out, or an unconfigured chain) disables
it entirely.

The read-side mapping is covered too: the ``toolPolicy`` block is the
ceiling's ONLY source — settings files still carrying the retired flat
keys load as ignored orphans (docs/tool-policy.md).
"""

from ralphman.testing import bootstrap  # noqa: F401
import unittest

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from tools.core.tool_policy import (  # noqa: E402
    PolicyContext,
    ResultCeilingPolicy,
    build_result_ceiling,
)
from tools.core.outcome import ToolOutcome  # noqa: E402
from ralphman.settings.defaults import DEFAULTS  # noqa: E402
from tools.support.db_template import (  # noqa: E402
    BoardToolTemplateMixin,
    ShellDetectionMixin,
)
from tools.support.hedge_truncation import truncate_hedged  # noqa: E402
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
    return ("\n... truncated: %d chars omitted "
            "(toolPolicy.resultCeiling.chars=%d) ...\n" % (omitted, max_chars))


def _outcome(result, tool="goal_list"):
    """A minimal ToolOutcome for the member-contract tests."""
    return ToolOutcome(
        result=result, exit_code=None, duration_s=0.0, timed_out=False,
        command="", metadata={"tool": tool})


class ResultCeilingMemberTests(unittest.TestCase):
    """The member's contract over a ToolOutcome, independent of dispatch."""

    def test_under_ceiling_is_unchanged(self):
        policy = ResultCeilingPolicy(default_chars=10)
        outcome = _outcome("abc")
        self.assertIs(policy.apply(outcome, PolicyContext()), outcome)
        # Exactly at the ceiling: the shared helper is a no-op, so the
        # member hands back the outcome it was given (no marker, no
        # copy).
        at_ceiling = _outcome("abcde")
        self.assertIs(policy.apply(at_ceiling, PolicyContext()), at_ceiling)

    def test_over_ceiling_keeps_head_and_tail_with_marker(self):
        policy = ResultCeilingPolicy(default_chars=100)
        result = "abcdefghij" * 12  # 120 chars, no newlines
        # Shared-helper arithmetic: head budget 100 // 3 = 33; the
        # placeholder marker (3-digit omitted) is 73 chars, so the
        # tail budget is 100 - 73 - 33 = max(-6, 1) = 1. One line,
        # no seam: both sides are raw char cuts — the tail is the
        # single last char, the marker's own newline.
        out = policy.apply(_outcome(result), PolicyContext())
        self.assertEqual(
            out.result,
            result[:33] + _marker(86, 100) + "j")
        # The retained content (everything but the marker line) fits
        # the ceiling; the marker line adds its own length on top —
        # the shared helper's documented bound.
        self.assertLessEqual(len(out.result) - len(_marker(0, 100)), 100)

    def test_whole_line_seams_honored(self):
        # 17-char lines ("lineNNN\n" + "y" * 9), 20 lines = 340
        # chars; a 200-char ceiling leaves a 75-char placeholder
        # marker (3-digit omitted), so the budgets are 66 (head) and
        # 200 - 75 - 66 = 59 (tail). The head budget (66) lands 8
        # chars into line 003's y-run — the newline ending line 003
        # sits at index 68, outside the budget — so no seam applies
        # to the head and it is a raw cut: 3 whole lines + 8 y-chars
        # = 59 chars. The tail budget point is 340 - 59 = 281 (mid
        # line 016's y-run), so the tail seam extends forward to the
        # newline ending line 017, leaving the 9 y-chars of line
        # 017, lines 018 and 019 = 43 chars. Retained is 59 + 43 =
        # 102 <= 200.
        policy = ResultCeilingPolicy(default_chars=200)
        result = "".join("line%03d\n" % i + "y" * 9 for i in range(20))
        out = policy.apply(_outcome(result), PolicyContext())
        line = lambda i: "line%03d\n" % i + "y" * 9  # noqa: E731
        head = line(0) + line(1) + line(2) + line(3)[:8]
        tail = line(17)[8:] + line(18) + line(19)
        expected = head + _marker(238, 200) + tail
        self.assertEqual(out.result, expected)
        # The retained content never exceeds the ceiling; the marker
        # line adds its own length on top (the helper's invariant).
        self.assertLessEqual(len(out.result) - len(_marker(0, 200)), 200)

    def test_no_newline_beyond_budget_falls_back_to_char_cut(self):
        # Cap 66: head budget 22, placeholder marker 60 chars ->
        # tail budget max(66 - 60 - 22, 1) = 1. The first newline
        # sits at index 66, beyond the head budget: no whole line
        # fits, so the head falls back to a raw char cut (22 chars).
        # The tail budget point (69) sits past the newline with no
        # further newline, so the tail is a raw 1-char cut ("z").
        policy = ResultCeilingPolicy(default_chars=66)
        result = "abc" + "e" * 63 + "\n" + "zzz"  # 70 chars
        out = policy.apply(_outcome(result), PolicyContext())
        marker = _marker(47, 66)
        self.assertEqual(out.result, result[:22] + marker + "z")
        # Retained stays within the ceiling; the marker line is the
        # only addition on top.
        self.assertLessEqual(len(out.result) - len(marker), 66)

    def test_giant_single_line_falls_back_to_char_cut(self):
        # One line with no newline anywhere: both seams fall back to
        # a raw char cut at the budget.
        policy = ResultCeilingPolicy(default_chars=1000)
        out = policy.apply(_outcome("a" * 1500), PolicyContext())
        # Placeholder marker is 77 chars -> head 333, tail budget
        # 1000 - 77 - 333 = 590; retained 333 + 590 = 923 <= 1000
        # (no newline exists, so no seam adjustment applies), 577
        # omitted.
        self.assertEqual(out.result.count("\n"), 2)  # only the marker's own
        self.assertEqual(out.result, "a" * 333 + _marker(577, 1000)
                         + "a" * 590)
        self.assertLessEqual(len(out.result) - len(_marker(0, 1000)), 1000)

    def test_none_ceiling_or_none_result_passes_through(self):
        # No ceiling configured: applies() is False and the raw
        # outcome passes through untouched.
        policy = ResultCeilingPolicy()
        outcome = _outcome("abc")
        self.assertFalse(policy.applies("goal_list", PolicyContext()))
        self.assertIs(policy.apply(outcome, PolicyContext()), outcome)
        # A tool that produced no text: the member never fabricates one.
        capped = ResultCeilingPolicy(default_chars=10)
        empty = _outcome(None)
        self.assertIs(capped.apply(empty, PolicyContext()), empty)

    def test_explicit_none_override_is_an_opt_out(self):
        # A per-tool ``None`` override disables the ceiling for that
        # tool ONLY (applies() False -> the chain skips the member),
        # while the default still applies to every other tool.
        policy = ResultCeilingPolicy(default_chars=10,
                                     tools={"run_command": None})
        self.assertFalse(
            policy.applies("run_command", PolicyContext()))
        self.assertTrue(policy.applies("goal_list", PolicyContext()))
        # Even if apply() is somehow invoked for the opted-out tool,
        # the outcome is untouched (defensive, same contract).
        outcome = _outcome("abcdefghij" * 12, tool="run_command")
        self.assertIs(policy.apply(outcome, PolicyContext()), outcome)

    def test_per_tool_override_wins_over_the_default(self):
        # A ``run_command`` per-tool override: the member truncates
        # under the override AND the marker names the per-tool block
        # key the override read (not the cross-tool default's).
        policy = ResultCeilingPolicy(default_chars=100,
                                     tools={"run_command": 100})
        result = "abcdefghij" * 12  # 120 chars
        out = policy.apply(
            _outcome(result, tool="run_command"), PolicyContext())
        self.assertIn(
            "toolPolicy.resultCeiling.tools.run_command=100", out.result)
        # Retained content fits the ceiling (the marker line adds its
        # own length on top — the helper's documented bound).
        self.assertLessEqual(
            len(out.result)
            - len(_marker(0, 100).replace("resultCeiling.chars",
                                          "resultCeiling.tools.run_command")),
            100)
        # The default still governs tools without an override: a
        # tighter default cuts the same text under its own marker.
        tight = ResultCeilingPolicy(default_chars=66)
        other = tight.apply(_outcome(result), PolicyContext())
        self.assertIn("toolPolicy.resultCeiling.chars=66", other.result)
        self.assertEqual(
            other.result,
            result[:22] + _marker(97, 66) + result[-1:])

    def test_member_copies_the_outcome_metadata_and_images(self):
        # A truncating member must not lose the outcome's metadata or
        # image payloads: result policies only touch ``result``.
        policy = ResultCeilingPolicy(default_chars=50)
        outcome = ToolOutcome(
            result="x" * 200, exit_code=0, duration_s=1.5,
            timed_out=False, command="cmd",
            metadata={"tool": "run_command", "command": "cmd"},
            images=["img"])
        out = policy.apply(outcome, PolicyContext())
        self.assertNotEqual(out.result, outcome.result)
        self.assertEqual(out.metadata, outcome.metadata)
        self.assertEqual(out.images, ["img"])
        self.assertEqual(out.exit_code, 0)
        self.assertEqual(out.command, "cmd")


class BuildResultCeilingTests(unittest.TestCase):
    """The read-side mapping: the ``toolPolicy`` block is the only source."""

    def _policy(self, settings=None, engine="chat", flat_fallbacks=None):
        return build_result_ceiling(settings, engine=engine,
                                    flat_fallbacks=flat_fallbacks)

    def test_retired_flat_keys_are_ignored_orphans(self):
        # The flat keys are retired: a settings file still carrying
        # them loads without crash, but they do NOT feed the ceiling
        # (no fallback mapping, no per-tool override).
        policy = self._policy({"boardToolMaxChars": 2000, "maxOutput": 2500})
        self.assertIsNone(policy.default_chars)
        self.assertIsNone(policy.tool_overrides.get("run_command"))
        self.assertFalse(policy.applies("goal_list", PolicyContext()))

    def test_block_chars_is_the_default(self):
        policy = self._policy({"toolPolicy": {"resultCeiling": {
            "chars": 5000}}})
        self.assertEqual(policy.default_chars, 5000)

    def test_block_per_tool_overrides(self):
        policy = self._policy({"toolPolicy": {"resultCeiling": {
            "tools": {"run_command": 900, "goal_list": None}}}})
        self.assertEqual(policy.tool_overrides.get("run_command"), 900)
        self.assertIsNone(policy.tool_overrides.get("goal_list"))
        # The override the block does not set stays unset (no flat-key
        # fallback fills it).
        self.assertIsNone(policy.tool_overrides.get("compact"))

    def test_unconfigured_settings_keep_today_behavior(self):
        # No block: the cross-tool default is ``None`` (uncapped) —
        # an unconfigured call behaves exactly as before.
        policy = self._policy({})
        self.assertIsNone(policy.default_chars)
        self.assertFalse(policy.applies("goal_list", PolicyContext()))

    def test_defaults_block_carries_the_shipped_ceiling(self):
        # The block default is now the only ceiling source: the
        # shipped defaults resolve to a real ceiling.
        policy = self._policy({"toolPolicy": DEFAULTS["toolPolicy"]})
        self.assertEqual(policy.default_chars, 32000)

    def test_flat_fallbacks_view_for_dataclass_engines(self):
        # The loop/subagent engines read their caps from a dataclass,
        # not the settings dict: only the still-live
        # ``compactSummaryMaxChars`` flat key still rides in as a
        # ``flat_fallbacks`` compact override.
        policy = self._policy(
            None, engine="loop",
            flat_fallbacks={"compactSummaryMaxChars": 2500})
        self.assertIsNone(policy.default_chars)
        self.assertIsNone(policy.tool_overrides.get("run_command"))
        self.assertEqual(policy.tool_overrides.get("compact"), 2500)

    def test_malformed_values_are_tolerated(self):
        # A bool or a non-numeric string never breaks a turn: the
        # tolerant coercion resolves it to ``None`` (disabled).
        policy = self._policy({"toolPolicy": {"resultCeiling": {
            "chars": True}}})
        self.assertIsNone(policy.default_chars)
        policy = self._policy({"toolPolicy": {"resultCeiling": {
            "chars": "abc"}}})
        self.assertIsNone(policy.default_chars)


class BoardResultCeilingTests(BoardToolTemplateMixin, ShellDetectionMixin,
                              unittest.TestCase):
    """Dispatch-level coverage through the chat registry."""

    def dispatch(self, name, arguments, ceiling_policy=None):
        return execute_tool(
            name,
            arguments,
            workspace=self.workspace,
            shell=self.shell,
            shell_kind=self.kind,
            timeout=30,
            max_output=8000,
            board_path=self.board_path,
            policy_chain=ceiling_policy,
        )

    def _chain_with(self, settings=None, flat_fallbacks=None):
        from tools.core.tool_policy import ToolPolicyChain
        chain = ToolPolicyChain()
        chain.add(build_result_ceiling(
            settings, engine="chat", flat_fallbacks=flat_fallbacks))
        return chain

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
        capped = self.dispatch(
            "goal_list", {"limit": _MANY_ROWS},
            ceiling_policy=self._chain_with({"toolPolicy": {
                "resultCeiling": {"chars": _BIG_CEILING}}}))
        # The total rendered result never exceeds the ceiling.
        self.assertLessEqual(len(capped.result), _BIG_CEILING)
        # The marker names the omitted count and the setting.
        self.assertIn("chars omitted (toolPolicy.resultCeiling.chars=%d)"
                      % _BIG_CEILING, capped.result)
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
        result = self.dispatch(
            "goal_list", {},
            ceiling_policy=self._chain_with({"toolPolicy": {
                "resultCeiling": {"chars": _BIG_CEILING}}}))
        # A one-card board renders well under the ceiling; the result
        # carries no marker and dispatches unchanged.
        self.assertNotIn("truncated", result.result)
        self.assertIn("Alpha", result.result)

    def test_unconfigured_chain_keeps_no_ceiling(self):
        self._seed_big_rows()
        capped = self.dispatch(
            "goal_list", {"limit": _MANY_ROWS},
            ceiling_policy=self._chain_with({"toolPolicy": {
                "resultCeiling": {"chars": _BIG_CEILING}}}))
        without = self.dispatch(
            "goal_list", {"limit": _MANY_ROWS},
            ceiling_policy=self._chain_with({}))
        # Same call, ceiling on vs. unconfigured: only the capped run
        # carries the marker; the uncapped result is the full
        # rendering (the migration contract — an unconfigured settings
        # file behaves exactly as it did before the block existed).
        self.assertIn("omitted", capped.result)
        self.assertNotIn("omitted", without.result)
        self.assertGreater(len(without.result), _BIG_CEILING)

    def test_feature_tool_result_is_capped_too(self):
        # The ceiling covers the FEATURE dispatch table as well (the
        # same single wrap point in the dispatch choke point).
        # One big feature forces the rendering over the ceiling so
        # both sides of the hedge are exercised: ``feature_list``
        # renders the title per line, so the bulk rides the title.
        long_title = "F" * 25000
        self.store.create_feature(long_title)
        uncapped = self.dispatch("feature_list", {})
        self.assertGreater(len(uncapped.result), _BIG_CEILING)
        capped = self.dispatch(
            "feature_list", {},
            ceiling_policy=self._chain_with({"toolPolicy": {
                "resultCeiling": {"chars": _BIG_CEILING}}}))
        self.assertIn("chars omitted (toolPolicy.resultCeiling.chars=%d)"
                      % _BIG_CEILING, capped.result)
        # Single giant line: the raw-char fallback applies, and the
        # total still respects the ceiling.
        self.assertLessEqual(len(capped.result), _BIG_CEILING)

    def test_ceiling_is_cross_tool_not_board_only(self):
        # The ceiling is a cross-tool property: a file tool result is
        # capped through the same choke point, with the same
        # arithmetic as the board case (the shared helper is the one
        # contract).
        with open(self.workspace / "big.txt", "w", encoding="utf-8") as fh:
            fh.write("a" * 1500 + "\n")
        capped = self.dispatch(
            "read_file", {"path": "big.txt"},
            ceiling_policy=self._chain_with({"toolPolicy": {
                "resultCeiling": {"chars": 1000}}}))
        # The tool does not cut its own result at all; the chain
        # ceiling does — through the SAME shared helper the board case
        # uses (the one contract; the member must not fork it):
        # reconstruct the uncapped rendering, run ``truncate_hedged``
        # with the same ceiling and marker setting, and require
        # byte-for-byte equality.
        self.assertIn("chars omitted (toolPolicy.resultCeiling.chars=1000)",
                      capped.result)
        self.assertLessEqual(
            len(capped.result) - len(_marker(0, 1000)), 1000)
        header = "path: big.txt\nlines: 1-1 of 1\ncontent:\n"
        uncapped_render = header + "a" * 1500 + "\n"
        self.assertEqual(
            capped.result,
            truncate_hedged(uncapped_render, 1000,
                            "toolPolicy.resultCeiling.chars"))

    def test_defaults_block_is_the_shipped_ceiling_in_action(self):
        # The block default (DEFAULTS["toolPolicy"] — resultCeiling.chars
        # 32000) is now the ONLY ceiling source: a chain built from
        # the shipped defaults caps a big board result at 32000, with
        # the marker naming the block key path.
        default_chars = DEFAULTS["toolPolicy"]["resultCeiling"]["chars"]
        self._seed_big_rows()
        capped = self.dispatch(
            "goal_list", {"limit": _MANY_ROWS},
            ceiling_policy=self._chain_with({"toolPolicy": DEFAULTS["toolPolicy"]}))
        self.assertIn("chars omitted (toolPolicy.resultCeiling.chars=%d)"
                      % default_chars, capped.result)
        self.assertLessEqual(len(capped.result), default_chars)
        self.assertIn("Card 199", capped.result)

    def test_defaults_chain_caps_nothing_when_the_key_is_removed(self):
        # The contract's other side: with the block key removed the
        # ceiling disables itself (None) — the member is a
        # pass-through and the full rendering comes back.
        block = {"toolPolicy": {"resultCeiling": {
            "chars": None, "tools": {}}}}
        self._seed_big_rows()
        uncapped = self.dispatch(
            "goal_list", {"limit": _MANY_ROWS},
            ceiling_policy=self._chain_with(block))
        self.assertGreater(len(uncapped.result),
                           DEFAULTS["toolPolicy"]["resultCeiling"]["chars"])
        self.assertNotIn("omitted", uncapped.result)


if __name__ == "__main__":
    unittest.main()
