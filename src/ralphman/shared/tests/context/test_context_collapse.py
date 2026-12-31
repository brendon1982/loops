"""Tests for the collapse primitive in :mod:`shared.context_nudge`.

Extracted from ``test_context_pressure.py`` when that module's nudge
state machine and collapse primitive moved to
:mod:`shared.context_nudge` (the budget-arithmetic tests stay in
``test_context_pressure.py``). Covers the collapse primitive's
correctness: input untouched, recent results preserved, ids aligned
with the assistant's tool_calls.
"""

import sys
import unittest
from pathlib import Path

# Allow running this module directly (`python shared/tests/context/test_context_collapse.py`)
# as well as via discovery from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent.parent))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from shared.context_pressure import (
    collapse_tool_results,
)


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
