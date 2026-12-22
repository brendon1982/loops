"""Tests for :mod:`shared.context_pressure`.

Covers the percent math edge cases (missing usage, zero window,
rounding), the threshold fallbacks, the nudge-once state machine, and
the collapse primitive's correctness (input untouched, recent results
preserved, ids aligned with the assistant's tool_calls).
"""

import sys
import unittest
from pathlib import Path

# Allow running this module directly (`python shared/tests/test_context_pressure.py`)
# as well as via discovery from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from shared.context_pressure import (
    COMPACT_AT_PERCENT_DEFAULT,
    COMPACT_NUDGE_TEXT,
    NudgeDecision,
    collapse_tool_results,
    context_percent,
    nudge_text,
    resolve_compact_at_percent,
)


class ContextPercentTests(unittest.TestCase):
    def test_basic_percent(self):
        usage = {"prompt_tokens": 8000, "completion_tokens": 100}
        self.assertEqual(context_percent(usage, 10000), 80)

    def test_rounding(self):
        # 1250/10000 = 12.5% -> banker's rounding of round() is fine,
        # but check a non-tie case explicitly.
        self.assertEqual(context_percent({"prompt_tokens": 1200}, 10000), 12)
        self.assertEqual(context_percent({"prompt_tokens": 1260}, 10000), 13)

    def test_missing_usage_returns_none(self):
        self.assertIsNone(context_percent(None, 10000))
        self.assertIsNone(context_percent({}, 10000))

    def test_non_numeric_prompt_returns_none(self):
        self.assertIsNone(context_percent({"prompt_tokens": "abc"}, 10000))
        self.assertIsNone(context_percent({"prompt_tokens": None}, 10000))

    def test_non_dict_usage_returns_none(self):
        self.assertIsNone(context_percent(42, 10000))
        self.assertIsNone(context_percent("usage", 10000))

    def test_zero_window_returns_none(self):
        usage = {"prompt_tokens": 500}
        self.assertIsNone(context_percent(usage, 0))

    def test_negative_window_returns_none(self):
        usage = {"prompt_tokens": 500}
        self.assertIsNone(context_percent(usage, -100))

    def test_missing_or_non_numeric_window_returns_none(self):
        usage = {"prompt_tokens": 500}
        self.assertIsNone(context_percent(usage, None))
        self.assertIsNone(context_percent(usage, "big"))

    def test_numeric_string_window_is_accepted(self):
        usage = {"prompt_tokens": 500}
        self.assertEqual(context_percent(usage, "1000"), 50)

    def test_zero_prompt_tokens_is_zero_not_none(self):
        # A genuine zero-prompt call is not garbage; it is 0%.
        self.assertEqual(context_percent({"prompt_tokens": 0}, 10000), 0)


class ResolveCompactAtPercentTests(unittest.TestCase):
    def test_valid_value(self):
        self.assertEqual(resolve_compact_at_percent({"compactAtPercent": 65}), 65)

    def test_default_when_missing(self):
        self.assertEqual(
            resolve_compact_at_percent({}), COMPACT_AT_PERCENT_DEFAULT)

    def test_default_when_none_settings(self):
        self.assertEqual(
            resolve_compact_at_percent(None), COMPACT_AT_PERCENT_DEFAULT)

    def test_default_when_malformed(self):
        self.assertEqual(
            resolve_compact_at_percent({"compactAtPercent": "abc"}),
            COMPACT_AT_PERCENT_DEFAULT)
        self.assertEqual(
            resolve_compact_at_percent({"compactAtPercent": None}),
            COMPACT_AT_PERCENT_DEFAULT)

    def test_default_when_below_one(self):
        self.assertEqual(
            resolve_compact_at_percent({"compactAtPercent": 0}),
            COMPACT_AT_PERCENT_DEFAULT)
        self.assertEqual(
            resolve_compact_at_percent({"compactAtPercent": -5}),
            COMPACT_AT_PERCENT_DEFAULT)


class NudgeTextTests(unittest.TestCase):
    def test_percent_is_interpolated(self):
        text = nudge_text(87)
        self.assertIn("87", text)
        self.assertEqual(text, COMPACT_NUDGE_TEXT.format(percent=87))


class NudgeDecisionTests(unittest.TestCase):
    def _messages_with_tool(self):
        return [
            {"role": "user", "content": "go"},
            {"role": "assistant", "content": None, "tool_calls": [
                {"id": "call_1", "type": "function",
                 "function": {"name": "run_command", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "call_1", "content": "ok"},
        ]

    def test_no_nudge_without_usage(self):
        decision = NudgeDecision()
        self.assertFalse(decision.should_nudge(self._messages_with_tool(), {}))

    def test_no_nudge_below_threshold(self):
        decision = NudgeDecision()
        decision.observe({"prompt_tokens": 5000}, 10000)  # 50%
        self.assertFalse(decision.should_nudge(self._messages_with_tool(), {}))

    def test_nudge_at_threshold(self):
        decision = NudgeDecision()
        decision.observe({"prompt_tokens": 8000}, 10000)  # 80% = default
        self.assertTrue(decision.should_nudge(self._messages_with_tool(), {}))

    def test_nudge_respects_custom_threshold(self):
        decision = NudgeDecision()
        decision.observe({"prompt_tokens": 6000}, 10000)  # 60%
        settings = {"compactAtPercent": 60}
        self.assertTrue(decision.should_nudge(self._messages_with_tool(),
                                              settings))

    def test_nudge_at_most_once(self):
        decision = NudgeDecision()
        decision.observe({"prompt_tokens": 9000}, 10000)  # 90%
        messages = self._messages_with_tool()
        self.assertTrue(decision.should_nudge(messages, {}))
        # Even with even higher pressure the second check stays quiet.
        decision.observe({"prompt_tokens": 9900}, 10000)
        self.assertFalse(decision.should_nudge(messages, {}))

    def test_no_nudge_when_nothing_compactable(self):
        decision = NudgeDecision()
        decision.observe({"prompt_tokens": 9000}, 10000)
        # No tool results at all: suppressed, and the guard is NOT
        # consumed -- a later check with tool results still fires.
        self.assertFalse(decision.should_nudge(
            [{"role": "user", "content": "hi"}], {}))
        self.assertTrue(decision.should_nudge(self._messages_with_tool(), {}))

    def test_observe_skips_unusable_usage(self):
        decision = NudgeDecision()
        decision.observe(None, 10000)
        self.assertIsNone(decision.last_percent)
        decision.observe({"prompt_tokens": 9000}, 10000)
        self.assertEqual(decision.last_percent, 90)
        # A malformed follow-up does not zero the last known percent.
        decision.observe({"prompt_tokens": "x"}, 10000)
        self.assertEqual(decision.last_percent, 90)

    def test_observe_skips_bad_window(self):
        decision = NudgeDecision()
        decision.observe({"prompt_tokens": 9000}, 0)
        self.assertIsNone(decision.last_percent)

    def test_fresh_instance_resets_guard(self):
        # Each run gets a fresh decision: the once-guard is per run.
        first = NudgeDecision()
        first.observe({"prompt_tokens": 9000}, 10000)
        self.assertTrue(first.should_nudge(self._messages_with_tool(), {}))
        second = NudgeDecision()
        second.observe({"prompt_tokens": 9000}, 10000)
        self.assertTrue(second.should_nudge(self._messages_with_tool(), {}))


def _tool_message(call_id, content):
    return {"role": "tool", "tool_call_id": call_id, "content": content}


class CollapseToolResultsTests(unittest.TestCase):
    def test_input_list_and_dicts_untouched(self):
        original = [
            {"role": "user", "content": "go"},
            _tool_message("a", "first result"),
            _tool_message("b", "second result"),
            _tool_message("c", "third result"),
        ]
        snapshot = [dict(m) for m in original]
        result = collapse_tool_results(original, "did stuff")
        # The input list is unchanged -- same objects, same contents.
        self.assertEqual(original, snapshot)
        self.assertEqual(len(result), len(original))
        self.assertEqual(result[0], {"role": "user", "content": "go"})

    def test_recent_results_preserved_older_collapsed(self):
        messages = [
            _tool_message("a", "first result"),
            _tool_message("b", "second result"),
            _tool_message("c", "third result"),
        ]
        result = collapse_tool_results(messages, "did stuff", keep_recent=2)
        # Only the oldest (a) is collapsed; b and c stay verbatim.
        # The placeholder is a pointer: it says the result was dropped
        # and points at the compact tool call's summary.
        self.assertIn("dropped", result[0]["content"])
        self.assertIn("compact tool call's summary", result[0]["content"])
        # The placeholder must not embed the summary itself.
        self.assertNotIn("did stuff", result[0]["content"])
        self.assertEqual(result[1]["content"], "second result")
        self.assertEqual(result[2]["content"], "third result")

    def test_summary_not_duplicated_into_collapsed_rows(self):
        # The anti-duplication guarantee: with several rows collapsed,
        # no collapsed row may carry the summary text — the summary
        # reaches later context only via the compact tool call itself.
        messages = [
            _tool_message("a", "first result"),
            _tool_message("b", "second result"),
            _tool_message("c", "third result"),
            _tool_message("d", "fourth result"),
        ]
        result = collapse_tool_results(messages, "UNIQUE-SUMMARY-MARKER",
                                       keep_recent=1)
        collapsed = [m for i, m in enumerate(result) if i < 3]
        self.assertEqual(len(collapsed), 3)
        for m in collapsed:
            self.assertIn("dropped", m["content"])
            self.assertNotIn("UNIQUE-SUMMARY-MARKER", m["content"])

    def test_ids_and_order_preserved(self):
        messages = [
            {"role": "user", "content": "go"},
            _tool_message("a", "one"),
            {"role": "assistant", "content": None, "tool_calls": [
                {"id": "b", "type": "function",
                 "function": {"name": "f", "arguments": "{}"}}]},
            _tool_message("b", "two"),
            _tool_message("c", "three"),
            {"role": "user", "content": "later"},
        ]
        result = collapse_tool_results(messages, "summary", keep_recent=2)
        self.assertEqual([m.get("tool_call_id") for m in result
                          if m.get("role") == "tool"], ["a", "b", "c"])
        # Roles and non-tool messages keep their position.
        self.assertEqual([m["role"] for m in result],
                         ["user", "tool", "assistant", "tool", "tool", "user"])
        self.assertEqual(result[1]["tool_call_id"], "a")

    def test_fewer_results_than_keep_recent_no_collapse(self):
        messages = [_tool_message("a", "one"), _tool_message("b", "two")]
        result = collapse_tool_results(messages, "summary", keep_recent=5)
        self.assertEqual(result[0]["content"], "one")
        self.assertEqual(result[1]["content"], "two")

    def test_empty_and_no_tool_messages(self):
        self.assertEqual(collapse_tool_results([], "s"), [])
        messages = [{"role": "user", "content": "hi"}]
        self.assertEqual(collapse_tool_results(messages, "s"), messages)

    def test_extra_keys_preserved_on_collapsed_message(self):
        messages = [
            _tool_message("a", "one"),
            _tool_message("b", "two"),
        ]
        messages[0]["attachments"] = ["img"]
        result = collapse_tool_results(messages, "s", keep_recent=1)
        self.assertEqual(result[0]["attachments"], ["img"])

    def test_placeholder_is_summary_independent(self):
        # The placeholder carries no summary at all (pointer-only), so
        # an empty summary and no summary produce the same row.
        messages = [_tool_message("a", "one"), _tool_message("b", "two")]
        empty = collapse_tool_results(messages, "", keep_recent=1)
        none = collapse_tool_results(messages, None, keep_recent=1)
        self.assertIn("dropped", empty[0]["content"])
        self.assertEqual(empty[0]["content"], none[0]["content"])


if __name__ == "__main__":
    unittest.main()
