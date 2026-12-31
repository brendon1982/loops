"""Unit tests for the ContextRecovery bookkeeping fixes.

Complements the engine-level scenarios in ``test_context_recovery.py``
with direct assertions on the three accounting behaviours that module
proves only indirectly through run outcomes:

- ``rewind`` pops exactly the checkpoint-to-now range: turn content
  and a trailing user message appended after the checkpoint are
  deleted with the span, counted in ``popped_tokens``, and excluded
  from the next estimate — the anchor no longer over-counts deleted
  content.
- a collapse followed by a ladder rewind whose pop lands below the
  observation marker leaves the estimate over-counting by at most the
  collapse savings — the deliberate conservative residual, asserted as
  a bound (the accumulator is not reconciled with the deleted span).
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

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401,E402
from ralphman.shared.context_pressure import (  # noqa: E402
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
        # The construction: a checkpoint taken right before an
        # assistant append, then the turn's content and a trailing
        # user message appended after the checkpoint. Production
        # appends progress-phase user messages at step boundaries,
        # not mid-turn, so this shape is not a production sequence —
        # it is a direct test of the rewind primitive: whatever the
        # caller appended between the checkpoint and the rewind must
        # be popped with the span and counted in popped_tokens (the
        # alignment-era rewind deleted it silently and the anchor
        # still tokenised it — the next estimate over-counted the
        # deleted tokens).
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

        # The next estimate does not over-count: the popped content
        # is gone from the list AND was counted in popped_tokens. The
        # marker stays where production leaves it (it never moves
        # backward); the estimate slices from the marker to the list
        # end, and the pop shrank the list to below the marker, so
        # the counted slice is empty and the estimate is the anchor
        # alone — no manual marker surgery needed.
        estimate = rec.estimate()
        self.assertIsNotNone(estimate)
        self.assertLessEqual(len(messages), rec._observed_len)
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


class CollapseRewindInteractionTests(unittest.TestCase):
    """Collapse savings are not reconciled with a rewind below the marker.

    Deliberate behavior, asserted as a bound: a collapse before a
    rewind records savings for rows the rewind may delete, and the
    rewind leaves the accumulator untouched, so the estimate can
    over-count by up to the savings. The direction is conservative
    (an over-estimate triggers more rewind) and the next usable
    observation resets the accumulator.
    """

    def test_estimate_after_collapse_then_rewind_over_counts_by_at_most_savings(self):
        # The production sequence (steps.py order): a usable
        # observation and the next turn's checkpoint are both taken
        # right after a call returns, at the same list length — so
        # the newest checkpoint EQUALS the marker, and later turns
        # stack checkpoints above it. The ladder (collapse, then
        # rewind while over budget) pops the later checkpoints first
        # — at or above the marker, where the counted slice shrinks
        # without crossing it — and only its pop onto a checkpoint
        # below the marker deletes anchor-tokenised rows the collapse
        # had already shrunk. Production never moves the marker
        # backward.
        messages = [
            {"role": "system", "content": "seed"},
            _user("brief"),
        ]
        rec = ContextRecovery(messages, context_window=1000, max_tokens=20)
        rec.record_checkpoint()  # the seed checkpoint: length 2
        # Two turns below the marker the observation will land on:
        # the ladder's final pop deletes into them.
        messages.append(_assistant_turn("c0"))
        messages.append(_tool("c0", "a" * 400))
        rec.record_checkpoint()  # before the c1 turn append
        messages.append(_assistant_turn("c1"))
        messages.append(_tool("c1", "y" * 400))
        # The observed turn: checkpoint and observation both land at
        # length 6 (right after the call returned, before the
        # assistant append) — the checkpoint equals the marker.
        rec.record_checkpoint()  # before the c2 turn append
        rec.observe_usage({"prompt_tokens": 500, "completion_tokens": 10})
        messages.append(_assistant_turn("c2"))
        messages.append(_tool("c2", "z" * 400))
        # One more turn after the observation: its checkpoint stacks
        # above the marker. Four tool results in all, so collapse
        # keeps the newest two and shrinks c0 and c1; savings
        # accumulate against the 500 anchor (no further observation
        # between).
        rec.record_checkpoint()  # before the c3 turn append
        messages.append(_assistant_turn("c3"))
        messages.append(_tool("c3", "z" * 400))
        events: list[dict] = []
        emit = lambda kind, payload: events.append(payload)  # noqa: E731
        self.assertEqual(rec.collapse(emit), 2)
        savings = rec._collapse_savings
        self.assertGreater(savings, 0)

        # The ladder's rewind loop, pop by pop: the first lands on
        # the checkpoint above the marker (length 8, before turn c3)
        # — the counted slice shrinks without crossing it; the
        # second lands on the checkpoint equal to the marker
        # (length 6) — the counted slice empties; the third lands
        # strictly below the marker (length 4, before turn c1),
        # deleting anchor-tokenised rows including the c1 tool
        # result the collapse already shrank. The accumulator is
        # untouched by every pop.
        self.assertTrue(rec.rewind(emit))
        self.assertGreater(len(messages), rec._observed_len)
        self.assertTrue(rec.rewind(emit))
        self.assertEqual(len(messages), rec._observed_len)
        self.assertTrue(rec.rewind(emit))
        self.assertLess(len(messages), rec._observed_len)
        self.assertEqual(rec._collapse_savings, savings)

        # The counted slice is empty and the savings recorded for the
        # deleted rows are still subtracted, so the estimate is the
        # 500 anchor minus the un-reconciled savings — while the true
        # size of the surviving seed is smaller, because the anchor
        # still tokenises content the rewind deleted. Assert the
        # documented residual bound: the estimate never exceeds the
        # anchor alone, and the savings floor it at no less than the
        # anchor minus the savings (per-row savings never exceed
        # per-row tokens, so deleted content cannot under-count it;
        # the max(0, ...) floor covers the rest). The residual is
        # bounded, not eliminated.
        estimate = rec.estimate()
        self.assertIsNotNone(estimate)
        self.assertLessEqual(estimate, 500)
        self.assertGreaterEqual(estimate, max(0, 500 - savings))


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
