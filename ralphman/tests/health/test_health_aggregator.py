#!/usr/bin/env python3
"""Tests for the health aggregator: latest-report tracking, staleness,
aggregate verdict, and thread-safety.

Run with:  python -m unittest ralphman.tests.health.test_health_aggregator -v
"""

import os
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))

try:
    from ralphman.health.aggregator import HealthAggregator
    from ralphman.health.bus import HealthBus, HealthPublisher
    from ralphman.health.report import HealthReport
except ImportError:  # running with ralphman/ itself on sys.path
    from health.aggregator import HealthAggregator
    from health.bus import HealthBus, HealthPublisher
    from health.report import HealthReport


class FakeClock:
    """A controllable clock for staleness tests."""

    def __init__(self, start=1000.0):
        self.value = start

    def __call__(self):
        return self.value

    def advance(self, seconds):
        self.value += seconds


def build(stale_after=120.0, stale_thresholds=None, clock=None):
    """A bus + aggregator pair sharing a (fake) clock."""
    bus = HealthBus()
    agg = HealthAggregator(bus, stale_after=stale_after,
                           stale_thresholds=stale_thresholds,
                           now=clock or time.time)
    return bus, agg


def wait_for(condition, timeout=5.0):
    """Poll ``condition`` until true or the timeout expires."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if condition():
            return True
        time.sleep(0.01)
    return False


class LatestReportTests(unittest.TestCase):
    def test_latest_report_per_subsystem(self):
        bus, agg = build()
        bus.publish(HealthReport("a", "healthy", 1.0, {"n": 1}))
        bus.publish(HealthReport("b", "degraded", 2.0, {"n": 2}))
        bus.publish(HealthReport("a", "wedged", 3.0, {"n": 3}))
        self.assertTrue(wait_for(lambda: len(agg.snapshot()["subsystems"]) == 2))
        subs = agg.snapshot()["subsystems"]
        self.assertEqual(set(subs), {"a", "b"})
        self.assertEqual(subs["a"]["status"], "wedged")
        self.assertEqual(subs["a"]["published_at"], 3.0)
        self.assertEqual(subs["a"]["data"], {"n": 3})
        self.assertEqual(subs["b"]["status"], "degraded")

    def test_snapshot_carries_stale_threshold(self):
        # Each view carries the effective threshold so a frontend can
        # show how much headroom remains before the subsystem is flagged.
        bus, agg = build(stale_after=10.0,
                         stale_thresholds={"long-pass": 60.0})
        bus.publish(HealthReport("short", "healthy", 1.0))
        bus.publish(HealthReport("long-pass", "healthy", 1.0))
        self.assertTrue(wait_for(lambda: len(agg.snapshot()["subsystems"]) == 2))
        subs = agg.snapshot()["subsystems"]
        self.assertEqual(subs["short"]["stale_threshold"], 10.0)
        self.assertEqual(subs["long-pass"]["stale_threshold"], 60.0)

    def test_arbitrary_data_keys_survive(self):
        bus, agg = build()
        payload = {"cursor": 17, "nested": {"counts": [1, 2]}, "flag": True}
        bus.publish(HealthReport("s", "healthy", 1.0, payload))
        self.assertTrue(wait_for(lambda: "s" in agg.snapshot()["subsystems"]))
        self.assertEqual(agg.snapshot()["subsystems"]["s"]["data"], payload)

    def test_empty_snapshot_is_graceful(self):
        _, agg = build()
        snap = agg.snapshot()
        self.assertEqual(snap["status"], "healthy")
        self.assertEqual(snap["subsystems"], {})


class StalenessTests(unittest.TestCase):
    def test_stale_subsystem_flagged_wedged(self):
        clock = FakeClock()
        bus, agg = build(stale_after=10.0, clock=clock)
        bus.publish(HealthReport("consumer", "healthy", clock()))
        self.assertTrue(wait_for(lambda: "consumer" in agg.snapshot()["subsystems"]))
        # Heartbeat goes quiet: past the threshold, the last reported
        # status was healthy but the subsystem is surfaced as wedged.
        clock.advance(11.0)
        view = agg.snapshot()["subsystems"]["consumer"]
        self.assertTrue(view["stale"])
        self.assertEqual(view["status"], "healthy")
        self.assertEqual(view["effective_status"], "wedged")

    def test_fresh_subsystem_not_stale(self):
        clock = FakeClock()
        bus, agg = build(stale_after=10.0, clock=clock)
        bus.publish(HealthReport("consumer", "healthy", clock()))
        self.assertTrue(wait_for(lambda: "consumer" in agg.snapshot()["subsystems"]))
        clock.advance(9.0)
        view = agg.snapshot()["subsystems"]["consumer"]
        self.assertFalse(view["stale"])
        self.assertEqual(view["effective_status"], "healthy")

    def test_per_subsystem_threshold_override(self):
        clock = FakeClock()
        bus, agg = build(stale_after=10.0,
                         stale_thresholds={"long-pass": 60.0}, clock=clock)
        bus.publish(HealthReport("short", "healthy", clock()))
        bus.publish(HealthReport("long-pass", "healthy", clock()))
        self.assertTrue(wait_for(lambda: len(agg.snapshot()["subsystems"]) == 2))
        clock.advance(30.0)
        subs = agg.snapshot()["subsystems"]
        # The default threshold flags "short"; the override spares
        # "long-pass" (a subsystem that legitimately runs a long pass).
        self.assertTrue(subs["short"]["stale"])
        self.assertFalse(subs["long-pass"]["stale"])

    def test_set_stale_threshold_after_construction(self):
        clock = FakeClock()
        bus, agg = build(stale_after=10.0, clock=clock)
        bus.publish(HealthReport("s", "healthy", clock()))
        self.assertTrue(wait_for(lambda: "s" in agg.snapshot()["subsystems"]))
        agg.set_stale_threshold("s", 0.5)
        clock.advance(1.0)
        self.assertTrue(agg.snapshot()["subsystems"]["s"]["stale"])

    def test_fresh_heartbeat_clears_staleness(self):
        clock = FakeClock()
        bus, agg = build(stale_after=10.0, clock=clock)
        bus.publish(HealthReport("consumer", "healthy", clock()))
        self.assertTrue(wait_for(lambda: "consumer" in agg.snapshot()["subsystems"]))
        clock.advance(11.0)
        self.assertTrue(agg.snapshot()["subsystems"]["consumer"]["stale"])
        # The consumer wakes up and publishes again: no longer stale.
        bus.publish(HealthReport("consumer", "healthy", clock()))
        self.assertTrue(wait_for(
            lambda: not agg.snapshot()["subsystems"]["consumer"]["stale"]))


class VerdictTests(unittest.TestCase):
    def test_all_healthy_is_healthy(self):
        clock = FakeClock()
        bus, agg = build(clock=clock)
        bus.publish(HealthReport("a", "healthy", clock()))
        bus.publish(HealthReport("b", "healthy", clock()))
        self.assertTrue(wait_for(lambda: len(agg.snapshot()["subsystems"]) == 2))
        self.assertEqual(agg.snapshot()["status"], "healthy")

    def test_any_degraded_is_degraded(self):
        clock = FakeClock()
        bus, agg = build(clock=clock)
        bus.publish(HealthReport("a", "healthy", clock()))
        bus.publish(HealthReport("b", "degraded", clock()))
        self.assertTrue(wait_for(lambda: len(agg.snapshot()["subsystems"]) == 2))
        self.assertEqual(agg.snapshot()["status"], "degraded")

    def test_any_wedged_is_wedged(self):
        clock = FakeClock()
        bus, agg = build(clock=clock)
        bus.publish(HealthReport("a", "degraded", clock()))
        bus.publish(HealthReport("b", "wedged", clock()))
        self.assertTrue(wait_for(lambda: len(agg.snapshot()["subsystems"]) == 2))
        self.assertEqual(agg.snapshot()["status"], "wedged")

    def test_stale_subsystem_drives_wedged_verdict(self):
        clock = FakeClock()
        bus, agg = build(stale_after=10.0, clock=clock)
        bus.publish(HealthReport("a", "healthy", clock()))
        self.assertTrue(wait_for(lambda: "a" in agg.snapshot()["subsystems"]))
        clock.advance(11.0)
        self.assertEqual(agg.snapshot()["status"], "wedged")

    def test_wedged_beats_degraded(self):
        clock = FakeClock()
        bus, agg = build(clock=clock)
        bus.publish(HealthReport("a", "degraded", clock()))
        bus.publish(HealthReport("b", "wedged", clock()))
        self.assertTrue(wait_for(lambda: len(agg.snapshot()["subsystems"]) == 2))
        self.assertEqual(agg.snapshot()["status"], "wedged")


class ThreadSafetyTests(unittest.TestCase):
    def test_concurrent_publishers_and_readers(self):
        bus = HealthBus()
        agg = HealthAggregator(bus, stale_after=120.0)
        count = 50
        barrier = threading.Barrier(count)
        errors = []

        def publish(i):
            try:
                barrier.wait(timeout=5)
                bus.publish(HealthReport(f"sub-{i % 5}", "healthy",
                                         time.time(), {"i": i}))
            except Exception as exc:  # pragma: no cover - failure path
                errors.append(exc)

        def read():
            try:
                for _ in range(200):
                    snap = agg.snapshot()
                    for view in snap["subsystems"].values():
                        # Every view must be internally consistent.
                        assert set(view) == {"status", "published_at",
                                             "stale_threshold", "stale",
                                             "effective_status", "data"}
            except Exception as exc:  # pragma: no cover - failure path
                errors.append(exc)

        threads = [threading.Thread(target=publish, args=(i,))
                   for i in range(count)]
        threads.append(threading.Thread(target=read))
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)
        self.assertEqual(errors, [])
        self.assertTrue(bus.wait_idle(timeout=5))
        self.assertTrue(wait_for(lambda: len(agg.snapshot()["subsystems"]) == 5))
        self.assertEqual(agg.snapshot()["status"], "healthy")

    def test_publisher_heartbeat_end_to_end(self):
        # The zombie-consumer scenario: a publisher heartbeats each
        # work pass; when it wedges, heartbeats stop and the
        # aggregator flags it.
        clock = FakeClock()
        bus = HealthBus()
        publisher = HealthPublisher(bus, "chat-consumer")
        # The publisher stamps with the real clock; the aggregator's
        # fake clock starts far in the future so the heartbeat is
        # already recorded (and fresh) when it lands. The offset must
        # dwarf the staleness threshold: the heartbeat's real-clock
        # timestamp is ~10000s *behind* the fake clock, so the
        # threshold must be larger or the heartbeat reads as stale.
        clock.value = time.time() + 10_000.0
        agg = HealthAggregator(bus, stale_after=20_000.0, now=clock)
        publisher.heartbeat(cursor=1)
        # Wait until the dispatch thread has stored the report (the
        # bus dispatches on a worker thread, so the store lags the
        # publish).
        self.assertTrue(wait_for(
            lambda: "chat-consumer" in agg.snapshot()["subsystems"]))
        # The heartbeat is fresh relative to the fake clock.
        self.assertFalse(agg.snapshot()["subsystems"]["chat-consumer"]["stale"])
        self.assertEqual(agg.snapshot()["status"], "healthy")
        # The consumer wedges: no more heartbeats. Advance past the
        # threshold *and* wait until the aggregator observes it (the
        # fake clock is shared, so the staleness flip is immediate).
        clock.advance(21_000.0)
        self.assertTrue(wait_for(
            lambda: agg.snapshot()["subsystems"]["chat-consumer"]["stale"]))
        snap = agg.snapshot()
        self.assertEqual(snap["status"], "wedged")
        self.assertEqual(snap["subsystems"]["chat-consumer"]["effective_status"],
                         "wedged")


if __name__ == "__main__":
    unittest.main()
