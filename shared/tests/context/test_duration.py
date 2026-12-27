"""Unit tests for the shared elapsed-duration helper (:mod:`shared.duration`).

Covers: duration rendering (seconds/minutes/hours, sub-second,
negative/unparseable), same-day vs cross-day anchor stamp forms
(including the year-boundary case), missing-start and unparseable
degradation (the whole line is omitted), custom labels, and the
fire_ts fallback when no fire moment is given. All timestamps are
fixed unix floats -- the helper is pure and never consults a clock.
"""

import calendar
import sys
import unittest
from pathlib import Path

# Allow running this module directly (`python shared/tests/context/test_duration.py`)
# as well as via discovery from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent.parent))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from shared.duration import format_duration, format_waited_line

def _ts(year, month, day, hour, minute, second):
    return calendar.timegm((year, month, day, hour, minute, second, 0, 0, 0))


START = _ts(2024, 1, 15, 13, 0, 43)
END = _ts(2024, 1, 15, 13, 18, 53)  # START + 1090s = 18m 10s


class FormatDurationTests(unittest.TestCase):
    def test_seconds_only(self):
        self.assertEqual(format_duration(45), "45s")
        self.assertEqual(format_duration(0), "0s")

    def test_sub_second_rounds(self):
        self.assertEqual(format_duration(0.4), "0s")
        self.assertEqual(format_duration(0.6), "1s")

    def test_minutes_with_both_units(self):
        self.assertEqual(format_duration(4 * 60 + 12), "4m 12s")
        self.assertEqual(format_duration(18 * 60 + 10), "18m 10s")

    def test_minutes_only_when_zero_minutes(self):
        # The minutes part is omitted below one minute only.
        self.assertEqual(format_duration(59), "59s")

    def test_hours_zero_padded(self):
        self.assertEqual(format_duration(3600 + 120 + 30), "1h 02m 30s")
        self.assertEqual(format_duration(7200), "2h 00m 00s")

    def test_negative_degrades(self):
        self.assertEqual(format_duration(-5), "")

    def test_unparseable_degrades(self):
        for bad in (None, "abc", "", object()):
            self.assertEqual(format_duration(bad), "")


class SameDayStampTests(unittest.TestCase):
    def test_same_day_uses_short_stamps(self):
        line = format_waited_line(START, END, END)
        self.assertEqual(line,
                         "Waited: 18m 10s (registered 13:00:43, "
                         "fired 13:18:53)")

    def test_cross_day_uses_full_stamps(self):
        # Same wall-clock time, next calendar day.
        end_next = _ts(2024, 1, 16, 13, 18, 53)
        line = format_waited_line(START, end_next, end_next)
        self.assertEqual(line,
                         "Waited: 24h 18m 10s (registered "
                         "2024-01-15 13:00:43, fired "
                         "2024-01-16 13:18:53)")

    def test_year_boundary_uses_full_stamps(self):
        # Dec 31 -> Jan 1: same tm_yday numbers are not enough; the
        # year must be part of the comparison.
        dec31 = _ts(2023, 12, 31, 23, 0, 0)
        jan1 = _ts(2024, 1, 1, 1, 30, 0)
        line = format_waited_line(dec31, jan1, jan1)
        self.assertEqual(line,
                         "Waited: 2h 30m 00s (registered "
                         "2023-12-31 23:00:00, fired "
                         "2024-01-01 01:30:00)")

    def test_fire_ts_on_third_day_forces_full_stamps(self):
        # Both anchors share a day, but the fire moment is on another
        # day: the agreed rule compares BOTH anchors to fire_ts.
        other_day = _ts(2024, 2, 1, 0, 0, 0)
        line = format_waited_line(START, END, other_day)
        self.assertIn("2024-01-15 13:00:43", line)
        self.assertIn("2024-01-15 13:18:53", line)

    def test_unparseable_fire_ts_falls_back_to_full_stamps(self):
        line = format_waited_line(START, END, None)
        self.assertEqual(line,
                         "Waited: 18m 10s (registered "
                         "2024-01-15 13:00:43, fired "
                         "2024-01-15 13:18:53)")


class DegradationTests(unittest.TestCase):
    def test_missing_start_omits_whole_line(self):
        self.assertEqual(format_waited_line(None, END, END), "")
        self.assertEqual(format_waited_line("", END, END), "")

    def test_missing_end_omits_whole_line(self):
        self.assertEqual(format_waited_line(START, None, END), "")

    def test_unparseable_anchor_omits_whole_line(self):
        self.assertEqual(format_waited_line("not-a-number", END, END), "")
        self.assertEqual(format_waited_line(START, {}, END), "")

    def test_never_raises(self):
        for start, end, fire in [(None, None, None), ("x", "y", "z"),
                                 (-1, 2, 3), ([], {}, "")]:
            # Must return "" (or a string), never raise.
            self.assertIsInstance(
                format_waited_line(start, end, fire), str)


class LabelTests(unittest.TestCase):
    def test_custom_labels(self):
        line = format_waited_line(START, END, END,
                                  start_label="spawned",
                                  end_label="finished")
        self.assertEqual(line,
                         "Waited: 18m 10s (spawned 13:00:43, "
                         "finished 13:18:53)")

    def test_default_labels_are_watch_wording(self):
        line = format_waited_line(START, END, END)
        self.assertIn("registered 13:00:43", line)
        self.assertIn("fired 13:18:53", line)


if __name__ == "__main__":
    unittest.main()
