"""Tests for :mod:`shared.context_pressure`.

Covers the prompt-token parsing edge cases (missing usage, malformed
counts), the derived budget trigger (including the pin that it fires
where the old 80%-of-window trigger would not, and vice versa), the
nudge-once state machine, and the collapse primitive's correctness
(input untouched, recent results preserved, ids aligned with the
assistant's tool_calls).
"""

import sys
import unittest
from pathlib import Path

# Allow running this module directly (`python shared/tests/test_context_pressure.py`)
# as well as via discovery from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from shared.context_pressure import (
    COMPACT_NUDGE_TEXT,
    NUDGE_RESERVE_TOKENS,
    NudgeDecision,
    budget_threshold,
    collapse_tool_results,
    nudge_text,
    prompt_tokens,
)

#: The budget inputs the engine tests pin: window minus a 16,384
#: response cap minus the default reserve.
WINDOW = 128000
CAP = 16384
TRIGGER_LINE = WINDOW - CAP - NUDGE_RESERVE_TOKENS  # 111104


class PromptTokensTests(unittest.TestCase):
    def test_basic_parse(self):
        usage = {"prompt_tokens": 8000, "completion_tokens": 100}
        self.assertEqual(prompt_tokens(usage), 8000)

    def test_missing_usage_returns_none(self):
        self.assertIsNone(prompt_tokens(None))
        self.assertIsNone(prompt_tokens({}))

    def test_non_numeric_prompt_returns_none(self):
        self.assertIsNone(prompt_tokens({"prompt_tokens": "abc"}))
        self.assertIsNone(prompt_tokens({"prompt_tokens": None}))

    def test_non_dict_usage_returns_none(self):
        self.assertIsNone(prompt_tokens(42))
        self.assertIsNone(prompt_tokens("usage"))

    def test_zero_prompt_tokens_is_zero_not_none(self):
        # A genuine zero-prompt call is not garbage; it is 0.
        self.assertEqual(prompt_tokens({"prompt_tokens": 0}), 0)


class BudgetThresholdTests(unittest.TestCase):
    def test_due_above_the_trigger_line(self):
        # One token over the line: the budget is breached.
        self.assertTrue(budget_threshold(TRIGGER_LINE + 1, WINDOW, CAP))

    def test_not_due_at_the_trigger_line(self):
        # Exactly at the line is NOT a breach ("exceeds", not "reaches").
        self.assertFalse(budget_threshold(TRIGGER_LINE, WINDOW, CAP))

    def test_below_line_not_due(self):
        self.assertFalse(budget_threshold(50000, WINDOW, CAP))

    def test_none_tokens_never_due(self):
        self.assertFalse(budget_threshold(None, WINDOW, CAP))

    def test_larger_cap_moves_the_line_earlier(self):
        # A 64k response cap out of the 128k window puts the line at
        # 63k minus the reserve: the same prompt is fine with a small
        # cap and breaches with a large one.
        self.assertFalse(budget_threshold(60000, WINDOW, 64000))
        self.assertTrue(budget_threshold(63500, WINDOW, 64000))

    def test_reserve_shifts_the_line_earlier(self):
        line_zero = WINDOW - CAP
        self.assertFalse(budget_threshold(line_zero, WINDOW, CAP, reserve=0))
        self.assertTrue(budget_threshold(line_zero, WINDOW, CAP,
                                         reserve=NUDGE_RESERVE_TOKENS))

    def test_malformed_inputs_never_nudge(self):
        self.assertFalse(budget_threshold(5000, None, CAP))
        self.assertFalse(budget_threshold(5000, "big", CAP))
        self.assertFalse(budget_threshold(5000, WINDOW, None))
        self.assertFalse(budget_threshold(5000, 0, CAP))
        self.assertFalse(budget_threshold(5000, -100, CAP))

    def test_numeric_string_inputs_are_accepted(self):
        # The counts come from the model; the window/cap from settings
        # a caller may have built by hand as strings.
        self.assertTrue(budget_threshold(120000, str(WINDOW), str(CAP)))

    def test_budget_fires_where_the_old_percent_trigger_would_not(self):
        # The pin for the semantics change: window 10,000 with a 3,000
        # response cap puts the cliff (prompt + cap > window) at 7,000
        # tokens. A prompt of 6,800 (68% of the window) is below any
        # 80%-of-window trigger but only 200 tokens short of the cliff:
        # the budget trigger must fire where the percent trigger stays
        # quiet.
        prompt = 6800
        self.assertLess(prompt / 10000, 0.8)  # the percent trigger stays quiet
        self.assertEqual(10000 - 3000 - prompt, 200)  # the cliff is near
        self.assertTrue(budget_threshold(prompt, 10000, 3000))

    def test_budget_stays_quiet_where_the_old_percent_trigger_would_fire(self):
        # The reverse pin: window 128,000, small response cap 1,000 ->
        # the cliff sits at ~127,000. A prompt at 80% of the window
        # (102,400) crosses every percent-of-window threshold but leaves
        # ~24k tokens of runway: the budget trigger must NOT fire.
        self.assertTrue(102400 / 128000 >= 0.8)  # the old trigger fires here
        self.assertFalse(budget_threshold(102400, 128000, 1000))


class NudgeTextTests(unittest.TestCase):
    def test_room_is_interpolated(self):
        text = nudge_text(8700)
        self.assertIn("8700", text)
        self.assertEqual(text, COMPACT_NUDGE_TEXT.format(room=8700))


class NudgeDecisionTests(unittest.TestCase):
    def _messages_with_tool(self):
        return [
            {"role": "user", "content": "go"},
            {"role": "assistant", "content": None, "tool_calls": [
                {"id": "call_1", "type": "function",
                 "function": {"name": "run_command", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "call_1", "content": "ok"},
        ]

    def _should(self, decision):
        return decision.should_nudge(self._messages_with_tool(),
                                     context_window=WINDOW, max_tokens=CAP)

    def test_no_nudge_without_usage(self):
        decision = NudgeDecision()
        self.assertFalse(self._should(decision))

    def test_no_nudge_below_budget_line(self):
        decision = NudgeDecision()
        decision.observe({"prompt_tokens": 50000})  # well below the line
        self.assertFalse(self._should(decision))

    def test_nudge_above_budget_line(self):
        decision = NudgeDecision()
        decision.observe({"prompt_tokens": WINDOW})  # over the line
        self.assertTrue(self._should(decision))

    def test_bigger_response_cap_earns_the_nudge_earlier(self):
        # 64,000 of 128,000: quiet against a 16k cap (the line is
        # ~111k), due against a 64k cap (the line is ~63.5k).
        small_cap = NudgeDecision()
        small_cap.observe({"prompt_tokens": 64000})
        self.assertFalse(small_cap.should_nudge(self._messages_with_tool(),
                                                context_window=WINDOW,
                                                max_tokens=CAP))
        big_cap = NudgeDecision()
        big_cap.observe({"prompt_tokens": 64000})
        self.assertTrue(big_cap.should_nudge(self._messages_with_tool(),
                                             context_window=WINDOW,
                                             max_tokens=64000))

    def test_nudge_at_most_once(self):
        decision = NudgeDecision()
        decision.observe({"prompt_tokens": 127000})  # well over the line
        messages = self._messages_with_tool()
        self.assertTrue(decision.should_nudge(messages, context_window=WINDOW,
                                              max_tokens=CAP))
        # Even with even higher pressure the second check stays quiet.
        decision.observe({"prompt_tokens": 127500})
        self.assertFalse(decision.should_nudge(messages, context_window=WINDOW,
                                               max_tokens=CAP))

    def test_no_nudge_when_nothing_compactable(self):
        decision = NudgeDecision()
        decision.observe({"prompt_tokens": 127000})
        # No tool results at all: suppressed, and the guard is NOT
        # consumed -- a later check with tool results still fires.
        self.assertFalse(decision.should_nudge(
            [{"role": "user", "content": "hi"}], context_window=WINDOW,
            max_tokens=CAP))
        self.assertTrue(self._should(decision))

    def test_observe_skips_unusable_usage(self):
        decision = NudgeDecision()
        decision.observe(None)
        self.assertIsNone(decision.last_prompt_tokens)
        decision.observe({"prompt_tokens": 127000})
        self.assertEqual(decision.last_prompt_tokens, 127000)
        # A malformed follow-up does not zero the last known count.
        decision.observe({"prompt_tokens": "x"})
        self.assertEqual(decision.last_prompt_tokens, 127000)

    def test_room_left_reports_the_budget_gap(self):
        decision = NudgeDecision()
        self.assertIsNone(decision.room_left(WINDOW, CAP))
        decision.observe({"prompt_tokens": 100000})
        # 128000 - 16384 - 512 - 100000 = 11104 tokens of room.
        self.assertEqual(decision.room_left(WINDOW, CAP), 11104)

    def test_room_left_never_negative(self):
        decision = NudgeDecision()
        decision.observe({"prompt_tokens": 130000})  # already over the cliff
        self.assertEqual(decision.room_left(WINDOW, CAP), 0)

    def test_fresh_instance_resets_guard(self):
        # Each run gets a fresh decision: the once-guard is per run.
        first = NudgeDecision()
        first.observe({"prompt_tokens": 127000})
        self.assertTrue(self._should(first))
        second = NudgeDecision()
        second.observe({"prompt_tokens": 127000})
        self.assertTrue(self._should(second))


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
        # The placeholder is a plain pointer: it says the result was
        # dropped to save context.
        self.assertIn("dropped", result[0]["content"])
        self.assertNotIn("summary", result[0]["content"].lower())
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
