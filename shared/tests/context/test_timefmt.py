"""Unit tests for the shared UTC timestamp formatter (:mod:`shared.timefmt`).

Covers: ``None`` -> `""``, the known-UTC-value rendering, numeric
strings, the ``str(value)`` fallback for unparseable input, and the
``parse_utc`` seam (``None`` for absent/unparseable, a
``struct_time`` otherwise). All timestamps are fixed unix floats --
the formatter is pure and never consults a clock.
"""

import calendar
import sys
import unittest
from pathlib import Path

# Allow running this module directly (`python shared/tests/context/test_timefmt.py`)
# as well as via discovery from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent.parent))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from shared.timefmt import format_utc, parse_utc


def _ts(year, month, day, hour, minute, second):
    return calendar.timegm((year, month, day, hour, minute, second, 0, 0, 0))


KNOWN = _ts(2024, 1, 15, 13, 0, 43)


class FormatUtcTests(unittest.TestCase):
    def test_none_renders_empty(self):
        self.assertEqual(format_utc(None), "")

    def test_known_utc_value(self):
        self.assertEqual(format_utc(KNOWN), "2024-01-15 13:00:43")

    def test_epoch_zero(self):
        self.assertEqual(format_utc(0), "1970-01-01 00:00:00")

    def test_numeric_string_parses(self):
        self.assertEqual(format_utc("1705323643"), "2024-01-15 13:00:43")

    def test_unparseable_falls_back_to_str(self):
        self.assertEqual(format_utc("abc"), "abc")
        self.assertEqual(format_utc(object()), str(object()))


class ParseUtcTests(unittest.TestCase):
    def test_none_is_absent(self):
        self.assertIsNone(parse_utc(None))

    def test_unparseable_is_none(self):
        self.assertIsNone(parse_utc("abc"))
        self.assertIsNone(parse_utc(object()))

    def test_known_value_struct_time(self):
        gt = parse_utc(KNOWN)
        self.assertIsNotNone(gt)
        self.assertEqual((gt.tm_year, gt.tm_hour, gt.tm_min, gt.tm_sec),
                         (2024, 13, 0, 43))


if __name__ == "__main__":
    unittest.main()
