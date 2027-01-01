#!/usr/bin/env python3
"""Watch dispatcher tests: the fired-result text shape (pure formatter).

The agreed shapes (from the design review the user approved):

* Goal fire — header, the outcome-led ``Goal:`` line (DONE/FAILED +
  the iteration count), the extra-signal lines, the ``Waited:``
  line (registration -> fire anchors), then the bounded history.
* Feature fire — header, title/status/flag lines (the trigger
  explanation leads with the failed goals when the feature carries
  any), the ``Waited:`` line, the one-line goals summary, the
  created/updated stamps, then the history.

These tests call ``message_text.format_result`` directly with fixed
timestamps: the formatter is pure and never reads a clock, so every
assertion here is deterministic without a clock seam. The
``Waited:`` rendering itself is covered by
``shared/tests/context/test_duration.py``; what is covered here is the
placement, the label wording, the degradation, and the new lines.

Run with:  python -m unittest ralphman.tests.watch.test_watch_dispatcher_fire_shape -v
"""

from __future__ import annotations

import calendar
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "..", "migrations"))

# Per-module guard (network), installed below.
from ralphman.shared import network_guard  # noqa: E402


def setUpModule():
    network_guard.setUpModule()


def tearDownModule():
    network_guard.tearDownModule()

from ralphman.shared.duration import format_waited_line  # noqa: E402
from ralphman.watch_dispatcher import message_text  # noqa: E402


def _ts(year, month, day, hour, minute, second):
    """A deterministic UTC unix timestamp."""
    return calendar.timegm((year, month, day, hour, minute, second, 0, 0, 0))


#: Registered 13:00:43 UTC; fired 13:04:55 UTC — the agreed shape's
#: goal-fire example (4m 12s wait, same day).
REGISTERED = _ts(2024, 1, 15, 13, 0, 43)
FIRED = _ts(2024, 1, 15, 13, 4, 55)
#: A registration on the previous UTC day (cross-day anchor form).
PREVIOUS_DAY = _ts(2024, 1, 14, 23, 55, 0)


#: The fixture target id: hex digits so no test literal can trip the
#: repo guardrail's goal-id pattern ("goal" + 1-3 trailing digits).
_GOAL_ID = "abc12d"


def _goal_sub(created=REGISTERED, fired=FIRED) -> dict:
    return {"target_kind": "goal", "target_id": _GOAL_ID,
            "created": created, "fired_at": fired}


def _goal_target(column="failed", **extra) -> dict:
    target = {"title": "Investigate SSE reconnect storm",
              "column": column}
    target.update(extra)
    return target


def _feature_sub(created=REGISTERED, fired=FIRED) -> dict:
    return {"target_kind": "feature", "target_id": "f1",
            "created": created, "fired_at": fired}


def _feature_target(status="complete", **extra) -> dict:
    target = {"title": "Subagent adoption", "status": status,
              "created": REGISTERED, "updated": FIRED}
    target.update(extra)
    return target


def _history_row(from_col, to_col, reason, created):
    return {"from_column": from_col, "to_column": to_col,
            "reason": reason, "created": created}


class GoalFireShapeTest(unittest.TestCase):

    def test_done_outcome_line_with_iteration_count(self):
        # The goal-done case: the outcome-led line names DONE and the
        # iteration count; the Waited line sits after the time lines.
        history = [_history_row("todo", "wip", "scheduler", REGISTERED + 4)]
        result = message_text.format_result(
            _goal_sub(), _goal_target(column="done"),
            lambda kind, target_id: history,
            fire_ts=FIRED, safe_iterations=lambda card_id: 6)
        lines = result.splitlines()
        self.assertEqual(
            lines[0], "Watch fired: goal %s reached 'done' "
                      "(all times UTC)." % _GOAL_ID)
        self.assertEqual(lines[1],
                         'Goal: "Investigate SSE reconnect storm" '
                         "— DONE after 6 iterations.")
        self.assertIn("Column: done", result)
        self.assertIn("Waited: 4m 12s (registered 13:00:43, "
                      "fired 13:04:55)", result)

    def test_failed_outcome_line_with_iteration_count(self):
        # The goal-failure case: FAILED leads the second line; the
        # extra-signal lines (Exit status, Error) still render.
        history = [_history_row("wip", "failed", "loop", FIRED - 1)]
        target = _goal_target(column="failed", exit_status="error",
                              error="boom")
        result = message_text.format_result(
            _goal_sub(), target,
            lambda kind, target_id: history,
            fire_ts=FIRED, safe_iterations=lambda card_id: 6)
        self.assertIn('Goal: "Investigate SSE reconnect storm" '
                      "— FAILED after 6 iterations.", result)
        self.assertIn("Exit status: error", result)
        self.assertIn("Error: boom", result)
        # The history rows render under the Waited line.
        self.assertIn("Recent history:", result)
        self.assertIn("- wip -> failed (loop)", result)

    def test_outcome_line_omits_count_when_unavailable(self):
        # No iteration count (fetch returned None): the outcome line
        # renders without the count clause; nothing else changes.
        result = message_text.format_result(
            _goal_sub(), _goal_target(column="done"),
            lambda kind, target_id: [],
            fire_ts=FIRED, safe_iterations=lambda card_id: None)
        self.assertIn('Goal: "Investigate SSE reconnect storm" '
                      "— DONE.", result)
        self.assertNotIn("iteration", result)

    def test_waited_line_present_with_both_anchors(self):
        # Both anchors present: the Waited line carries the duration
        # and the short same-day stamps.
        result = message_text.format_result(
            _goal_sub(), _goal_target(),
            lambda kind, target_id: [],
            fire_ts=FIRED, safe_iterations=lambda card_id: 3)
        self.assertIn("Waited: 4m 12s (registered 13:00:43, "
                      "fired 13:04:55)", result)

    def test_missing_start_anchor_omits_waited_line(self):
        # No registration timestamp: the whole Waited line is omitted
        # (never a partial line); every other line is unchanged.
        sub = _goal_sub()
        sub["created"] = None
        result = message_text.format_result(
            sub, _goal_target(),
            lambda kind, target_id: [],
            fire_ts=FIRED, safe_iterations=lambda card_id: 3)
        self.assertNotIn("Waited:", result)
        self.assertIn('Goal: "Investigate SSE reconnect storm" '
                      "— FAILED after 3 iterations.", result)
        self.assertNotIn("Watch registered:", result)

    def test_cross_day_anchor_stamp_form(self):
        # A registration on the previous UTC day: both anchors render
        # as full YYYY-MM-DD HH:MM:SS stamps (the day-crossing rule
        # of the shared helper).
        result = message_text.format_result(
            _goal_sub(created=PREVIOUS_DAY), _goal_target(),
            lambda kind, target_id: [],
            fire_ts=FIRED, safe_iterations=lambda card_id: 3)
        # >= 1h renders zero-padded per the shared helper's documented form.
        self.assertIn("Waited: 13h 09m 55s (registered 2024-01-14 23:55:00, "
                      "fired 2024-01-15 13:04:55)", result)

    def test_end_anchor_falls_back_to_target_stamp(self):
        # No fire moment from the caller and no fired_at on the sub:
        # the target's finished_at is the end anchor.
        sub = _goal_sub()
        sub["fired_at"] = None
        target = _goal_target(column="done", finished_at=FIRED)
        result = message_text.format_result(
            sub, target, lambda kind, target_id: [],
            fire_ts=None, safe_iterations=lambda card_id: 3)
        self.assertIn("Waited: 4m 12s (registered 13:00:43, "
                      "fired 13:04:55)", result)

    def test_formatter_stays_pure_without_fetches(self):
        # The optional fetches may be omitted entirely (default
        # degradations): the outcome line carries no count and no
        # fetch is ever called.
        result = message_text.format_result(
            _goal_sub(), _goal_target(),
            lambda kind, target_id: [])
        self.assertIn('Goal: "Investigate SSE reconnect storm" '
                      "— FAILED.", result)


class FeatureFireShapeTest(unittest.TestCase):

    def test_goals_summary_counts(self):
        # The complete-case feature fire: the goals summary counts
        # done/failed/in-flight under the Waited line, before the
        # created/updated stamps.
        cards = [
            {"id": "g1", "title": "One", "column": "done"},
            {"id": "g2", "title": "Two", "column": "done"},
            {"id": "g3", "title": "Three", "column": "done"},
            {"id": "g4", "title": "Four", "column": "done"},
            {"id": "g5", "title": "Five", "column": "done"},
            {"id": "g6", "title": "Six", "column": "todo"},
            {"id": "g7", "title": "Seven", "column": "wip"},
        ]
        result = message_text.format_result(
            _feature_sub(), _feature_target(),
            lambda kind, target_id: [],
            fire_ts=FIRED, safe_feature_cards=lambda fid: cards)
        self.assertIn("Waited: 4m 12s (registered 13:00:43, "
                      "fired 13:04:55)", result)
        self.assertIn("Goals: 5 done, 2 in flight.", result)
        # Placement: the summary sits between the Waited line and the
        # Created stamp.
        lines = result.splitlines()
        waited = next(i for i, line in enumerate(lines)
                      if line.startswith("Waited:"))
        summary = next(i for i, line in enumerate(lines)
                       if line.startswith("Goals:"))
        created = next(i for i, line in enumerate(lines)
                       if line.startswith("Created:"))
        self.assertEqual(summary, waited + 1)
        self.assertEqual(created, summary + 1)

    def test_failed_goals_named_in_summary(self):
        # A failed goal is named in the summary: title and id.
        cards = [
            {"id": "g1", "title": "One", "column": "done"},
            {"id": "bad1", "title": "Broken", "column": "failed"},
            {"id": "wip1", "title": "Working", "column": "wip"},
        ]
        result = message_text.format_result(
            _feature_sub(), _feature_target(status="running",
                                            needs_attention=1),
            lambda kind, target_id: [],
            fire_ts=FIRED, safe_feature_cards=lambda fid: cards)
        self.assertIn('Goals: 1 done, 1 FAILED — "Broken" (bad1) (see goal), '
                      "1 in flight.", result)

    def test_summary_overflow_named(self):
        # More than two failed goals: the first two are named plus an
        # overflow count.
        cards = [
            {"id": "b1", "title": "A", "column": "failed"},
            {"id": "b2", "title": "B", "column": "failed"},
            {"id": "b3", "title": "C", "column": "failed"},
        ]
        result = message_text.format_result(
            _feature_sub(), _feature_target(status="running",
                                            needs_attention=1),
            lambda kind, target_id: [],
            fire_ts=FIRED, safe_feature_cards=lambda fid: cards)
        self.assertIn('"A" (b1), "B" (b2) (+1 more)', result)
        self.assertIn("3 FAILED", result)

    def test_summary_omitted_without_cards(self):
        # No goals under the feature: the summary line is absent.
        result = message_text.format_result(
            _feature_sub(), _feature_target(),
            lambda kind, target_id: [],
            fire_ts=FIRED, safe_feature_cards=lambda fid: [])
        self.assertNotIn("Goals:", result)

    def test_trigger_explanation_leads_with_failure(self):
        # The needs-attention trigger while the feature is still
        # 'running': the explanation names the failed goals first and
        # keeps the flag/status phrasing.
        cards = [{"id": "bad1", "title": "Broken", "column": "failed"}]
        result = message_text.format_result(
            _feature_sub(), _feature_target(status="running",
                                            needs_attention=1),
            lambda kind, target_id: [],
            fire_ts=FIRED, safe_feature_cards=lambda fid: cards)
        self.assertIn("Trigger: a goal of this feature failed — "
                      '"Broken" (bad1) (needs-attention flag set) '
                      "while the feature is still 'running'.", result)

    def test_trigger_falls_back_without_failed_goals(self):
        # The flag set but no failed card visible (e.g. the flag was
        # cleared after the goal moved on): the plain explanation
        # renders.
        result = message_text.format_result(
            _feature_sub(), _feature_target(status="running",
                                            needs_attention=1),
            lambda kind, target_id: [],
            fire_ts=FIRED, safe_feature_cards=lambda fid: [])
        self.assertIn("Trigger: a goal of this feature failed "
                      "(needs-attention flag set) while the feature "
                      "is still 'running'.", result)

    def test_waited_line_uses_shared_helper_form(self):
        # The line is byte-for-byte the shared helper's output (the
        # formatter imports it; no duration logic is re-implemented).
        expected = format_waited_line(REGISTERED, FIRED, FIRED)
        result = message_text.format_result(
            _feature_sub(), _feature_target(),
            lambda kind, target_id: [],
            fire_ts=FIRED, safe_feature_cards=lambda fid: [])
        self.assertIn(expected, result)


if __name__ == "__main__":
    unittest.main()
