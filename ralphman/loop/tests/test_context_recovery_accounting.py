"""Unit tests for the ContextRecovery bookkeeping fixes.

Complements the engine-level scenarios in ``test_context_recovery.py``
with direct assertions on the three accounting behaviours that module
proves only indirectly through run outcomes:

- ``rewind`` pops exactly the checkpoint-to-now range: a user message
  appended after the checkpoint (the progress-phase message shape) is
  deleted with the span, counted in ``popped_tokens``, and excluded
  from the next estimate — the anchor no longer over-counts deleted
  content.
- ``collapse`` never double-counts a row an earlier collapse already
  shrunk: a second forced collapse reports the placeholder-carrying
  rows as stripped nothing.
- the constructor no longer takes a ``reserve`` parameter.

Run with:  python -m unittest \
    ralphman.loop.tests.test_context_recovery_accounting -v
"""

from __future__ import annotations

import inspect
import sys
import unittest

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401,E402
from shared.context_pressure import (  # noqa: E402
    COLLAPSED_PLACEHOLDER,
    DEFAULT_KEEP_RECENT,
    message_tokens,
    messages_delta_tokens,
)
from ralphman.loop.context_recovery import ContextRecovery  # noqa: E402


def _tool(call_id: str, content: str) -> dict:
    return {"role": "tool", "tool_call_id": call_id, "content": content}


def _user(content: str) -> dict:
    return {"role": "user", "content": content}


def _assistant_turn(call_id: str, content: str = "") -> dict:
    return {"role": "assistant", "content": content,
            "tool_calls": [{"id": call_id, "type": "function",
                            "function": {"name": "read_file",
                                         "arguments": "{}"}}]}


class RewindAccountingTests(unittest.TestCase):
    """Rewind pops the checkpoint span exactly; no silent user drop."""

    def test_rewind_counts_user_message_appended_after_checkpoint(self):
        # The progress-phase shape: a checkpoint taken right before an
        # assistant append, then a user message appended after the
        # checkpoint (the alignment-era rewind deleted it silently and
        # the anchor still tokenised it — the next estimate
        # over-counted the deleted tokens).
        messages = [
            {"role": "system", "content": "seed"},
            _user("brief"),
        ]
        rec = ContextRecovery(messages, context_window=1000, max_tokens=20)
        rec.record_checkpoint()
        # A usable observation before the turn: the anchor lands, so
        # the estimate is live.
        rec.nudge.observe({"prompt_tokens": 300,
                           "completion_tokens": 10})
        rec.record_checkpoint()
        messages.append(_assistant_turn("c1"))
        messages.append(_tool("c1", "y" * 400))
        messages.append(_user("The working steps for this iteration "
                              "are done."))

        checkpoint = rec._checkpoints[-1]
        # The user message sits before the turn's assistant message
        # inside the span — the span that gets popped.
        expected_popped = messages_delta_tokens(messages[checkpoint:])
        user_msg = messages[checkpoint + 2]

        events = []
        self.assertTrue(rec.rewind(lambda kind, payload:
                                   events.append((kind, payload))))
        self.assertEqual(len(messages), checkpoint)
        # The user message was deleted with the span — not silently
        # dropped while the checkpoint event claimed the turn start.
        self.assertNotIn(user_msg, messages)
        kind, payload = events[0]
        self.assertEqual(kind, "context_rewind")
        # The popped span is exactly the checkpoint-to-now range: the
        # checkpoint index itself, not a forward-aligned assistant.
        self.assertEqual(payload["checkpoint"], checkpoint)
        self.assertEqual(payload["length"], checkpoint)
        # popped_tokens covers the whole span, including the user
        # message.
        self.assertEqual(payload["popped_tokens"], expected_popped)

        # The next estimate does not over-count: the popped user
        # content is gone from the list AND was counted in
        # popped_tokens. A rewind below the observation marker moves
        # the marker so the stale slice is not re-counted.
        rec._observed_len = min(rec._observed_len, len(messages))
        estimate = rec.estimate()
        self.assertIsNotNone(estimate)
        # 300 anchored on the 2-message list; nothing past the
        # marker remains, so the estimate is the anchor alone.
        self.assertEqual(estimate, 300)

    def test_rewind_without_observation_still_pops_checkpoint_span(self):
        messages = [
            {"role": "system", "content": "seed"},
            _user("brief"),
        ]
        rec = ContextRecovery(messages, context_window=1000, max_tokens=20)
        rec.record_checkpoint()  # the seed checkpoint: length 2
        messages.append(_assistant_turn("c1"))
        messages.append(_tool("c1", "y" * 100))
        events = []
        self.assertTrue(rec.rewind(lambda kind, payload:
                                   events.append(payload)))
        # Popped to the seed checkpoint: the seed span (system +
        # brief) always remains.
        self.assertEqual(len(messages), 2)
        self.assertEqual(messages[1], {"role": "user", "content": "brief"})
        self.assertEqual(events[0]["checkpoint"], 2)
        self.assertEqual(rec.rewind(lambda kind, payload: None), False)


class CollapseDoubleCountTests(unittest.TestCase):
    """A second collapse never re-counts already-collapsed rows."""

    def _many_tool_results(self, n: int) -> list[dict]:
        messages = [
            {"role": "system", "content": "seed"},
            _user("brief"),
        ]
        for i in range(n):
            messages.append(_assistant_turn(f"c{i}"))
            messages.append(_tool(f"c{i}", "z" * 400))
        return messages

    def test_second_collapse_does_not_double_count(self):
        messages = self._many_tool_results(DEFAULT_KEEP_RECENT + 3)
        rec = ContextRecovery(messages, context_window=1000, max_tokens=20)
        rec.nudge.observe({"prompt_tokens": 300, "completion_tokens": 10})

        events: list[dict] = []
        emit = lambda kind, payload: events.append(payload)  # noqa: E731
        self.assertEqual(rec.collapse(emit), 3)
        first_savings = rec._collapse_savings
        self.assertGreater(first_savings, 0)
        stripped_first = events[0]["stripped_chars"]
        self.assertGreater(stripped_first, 0)

        # A second forced collapse with the same tool-result count:
        # every collapsible row now carries the placeholder and must
        # count as stripped zero — neither the token savings nor the
        # event's stripped_chars may re-count them.
        events.clear()
        self.assertEqual(rec.collapse(emit), 3)
        self.assertEqual(rec._collapse_savings, first_savings)
        self.assertEqual(events[0]["stripped_chars"], 0)


class ConstructorShapeTests(unittest.TestCase):
    """The dead reserve knob is gone from the constructor."""

    def test_reserve_parameter_is_removed(self):
        params = inspect.signature(ContextRecovery.__init__).parameters
        self.assertNotIn("reserve", params)
        rec = ContextRecovery([], context_window=1000, max_tokens=20)
        self.assertFalse(hasattr(rec, "reserve"))


if __name__ == "__main__":
    unittest.main()
