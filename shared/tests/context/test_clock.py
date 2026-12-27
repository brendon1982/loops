"""Unit tests for the clock protocol (:mod:`shared.clock`) and the
:class:`~shared.testing.FakeClock` test double.

Covers: protocol shape (abstract methods, subclassing), RealClock
delegation to the ``time`` module, FakeClock advance/sleep recording/
virtual-time semantics, and FakeClock thread safety under concurrent
sleepers and advancers.
"""

import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

# Allow running this module directly (`python shared/tests/context/test_clock.py`)
# as well as via discovery from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent.parent))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from shared.clock import Clock, RealClock, get_clock, set_clock
from shared.testing import FakeClock


class ClockProtocolTest(unittest.TestCase):
    """The protocol must stay minimal and abstract."""

    def test_clock_is_abstract_and_cannot_be_instantiated(self):
        with self.assertRaises(TypeError):
            Clock()  # type: ignore[abstract]

    def test_clock_declares_exactly_the_three_primitives(self):
        abstract = Clock.__abstractmethods__
        self.assertEqual(
            set(abstract), {"now", "monotonic", "sleep"}
        )

    def test_clock_has_no_virtual_time_machinery(self):
        # advance()/virtual-time helpers belong to the test double only;
        # the production protocol must not grow them.
        for name in ("advance", "set_time", "tick"):
            self.assertFalse(
                hasattr(Clock, name),
                f"Clock must not expose {name}(); it is a test concern",
            )

    def test_real_clock_is_a_clock(self):
        self.assertIsInstance(RealClock(), Clock)

    def test_incomplete_subclass_cannot_be_instantiated(self):
        class HalfClock(Clock):
            def now(self) -> float:
                return 0.0

        with self.assertRaises(TypeError):
            HalfClock()  # type: ignore[abstract]


class RealClockTest(unittest.TestCase):
    """RealClock must delegate byte-identically to the time module."""

    def test_now_delegates_to_time_time(self):
        with mock.patch("shared.clock.time.time", return_value=1234.5):
            self.assertEqual(RealClock().now(), 1234.5)

    def test_monotonic_delegates_to_time_monotonic(self):
        with mock.patch("shared.clock.time.monotonic", return_value=77.0):
            self.assertEqual(RealClock().monotonic(), 77.0)

    def test_sleep_delegates_to_time_sleep(self):
        with mock.patch("shared.clock.time.sleep") as fake_sleep:
            RealClock().sleep(2.5)
        fake_sleep.assert_called_once_with(2.5)

    def test_sleep_actually_waits(self):
        clock = RealClock()
        before = clock.monotonic()
        clock.sleep(0.05)
        elapsed = clock.monotonic() - before
        self.assertGreaterEqual(elapsed, 0.04)

    def test_get_clock_returns_a_clock(self):
        self.assertIsInstance(get_clock(), Clock)

    def test_set_clock_and_reset(self):
        fake = FakeClock()
        try:
            set_clock(fake)
            self.assertIs(get_clock(), fake)
        finally:
            set_clock(None)
        self.assertIsInstance(get_clock(), Clock)


class FakeClockBasicTest(unittest.TestCase):
    """Virtual-time semantics of the test double."""

    def test_starts_at_zero(self):
        clock = FakeClock()
        self.assertEqual(clock.now(), 0.0)
        self.assertEqual(clock.monotonic(), 0.0)

    def test_accepts_start_offset(self):
        clock = FakeClock(start=1000.0)
        self.assertEqual(clock.now(), 1000.0)

    def test_time_only_moves_via_advance(self):
        clock = FakeClock()
        clock.now()
        clock.monotonic()
        self.assertEqual(clock.now(), 0.0)
        clock.advance(5.0)
        self.assertEqual(clock.now(), 5.0)
        clock.advance(2.5)
        self.assertEqual(clock.monotonic(), 7.5)

    def test_sleep_returns_instantly_and_records(self):
        clock = FakeClock()
        before = clock.monotonic()
        clock.sleep(30.0)
        # Virtual time is untouched by sleep.
        self.assertEqual(clock.monotonic(), before)
        self.assertEqual(clock.sleeps, [30.0])

    def test_waited_at_least(self):
        clock = FakeClock()
        self.assertFalse(clock.waited_at_least(10.0))
        clock.sleep(4.0)
        clock.sleep(7.0)
        self.assertFalse(clock.waited_at_least(12.0))
        self.assertTrue(clock.waited_at_least(11.0))
        self.assertEqual(clock.total_slept(), 11.0)

    def test_advance_rejects_negative(self):
        clock = FakeClock()
        with self.assertRaises(ValueError):
            clock.advance(-1.0)

    def test_fake_clock_is_a_clock(self):
        self.assertIsInstance(FakeClock(), Clock)


class FakeClockThreadSafetyTest(unittest.TestCase):
    """FakeClock must be safe under concurrent flush/poll-style threads."""

    def test_concurrent_sleepers_record_every_request(self):
        clock = FakeClock()
        errors: list[BaseException] = []

        def sleeper(n: int) -> None:
            try:
                for _ in range(200):
                    clock.sleep(0.01)
                    clock.now()
            except BaseException as exc:  # pragma: no cover - failure path
                errors.append(exc)

        threads = [threading.Thread(target=sleeper, args=(i,)) for i in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)
        self.assertEqual(errors, [])
        self.assertEqual(len(clock.sleeps), 8 * 200)

    def test_concurrent_advance_and_readers_stay_consistent(self):
        clock = FakeClock()
        errors: list[BaseException] = []
        observed: list[float] = []

        def advancer() -> None:
            try:
                for _ in range(300):
                    clock.advance(0.001)
            except BaseException as exc:  # pragma: no cover - failure path
                errors.append(exc)

        def reader() -> None:
            try:
                for _ in range(300):
                    value = clock.monotonic()
                    # A reading taken while another thread advances must
                    # never be a torn/partial value.
                    observed.append(value)
                    clock.sleep(0.0)
            except BaseException as exc:  # pragma: no cover - failure path
                errors.append(exc)

        threads = (
            [threading.Thread(target=advancer)]
            + [threading.Thread(target=reader) for _ in range(4)]
        )
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)
        self.assertEqual(errors, [])
        # Final virtual time = 300 advances of 0.001.
        self.assertAlmostEqual(clock.now(), 0.3, places=9)
        # Every observed value is a genuine virtual-time reading.
        for value in observed:
            self.assertGreaterEqual(value, 0.0)
            self.assertLessEqual(value, 0.3 + 1e-9)


if __name__ == "__main__":
    unittest.main()
