#!/usr/bin/env python3
"""Tests for the in-memory health bus, report model, and publisher base."""

import os
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))

try:
    from ralphman.health.bus import HealthBus, HealthPublisher
    from ralphman.health.report import HealthReport
except ImportError:  # running with ralphman/ itself on sys.path
    from health.bus import HealthBus, HealthPublisher
    from health.report import HealthReport


class BusRoundTripTests(unittest.TestCase):
    def test_publish_subscribe_round_trip(self):
        bus = HealthBus()
        received = []
        bus.subscribe(received.append)
        report = HealthReport("chat-consumer", "healthy", 1.0, {"seq": 7})
        bus.publish(report)
        self.assertEqual(received, [report])

    def test_multiple_subscribers_all_receive(self):
        bus = HealthBus()
        first, second = [], []
        bus.subscribe(first.append)
        bus.subscribe(second.append)
        bus.publish(HealthReport("s", "healthy", 1.0))
        self.assertEqual(len(first), 1)
        self.assertEqual(len(second), 1)

    def test_unsubscribe_stops_delivery(self):
        bus = HealthBus()
        received = []
        bus.subscribe(received.append)
        bus.unsubscribe(received.append)  # different bound method object
        # Unsubscribing an unknown callback is idempotent.
        bus.unsubscribe(lambda r: None)
        bus.publish(HealthReport("s", "healthy", 1.0))
        self.assertEqual(received, [])

    def test_latest_report_per_subsystem_snapshot(self):
        bus = HealthBus()
        bus.publish(HealthReport("a", "healthy", 1.0, {"n": 1}))
        bus.publish(HealthReport("b", "degraded", 2.0, {"n": 2}))
        bus.publish(HealthReport("a", "wedged", 3.0, {"n": 3}))
        snapshot = bus.snapshot()
        self.assertEqual(set(snapshot), {"a", "b"})
        self.assertEqual(snapshot["a"].status, "wedged")
        self.assertEqual(snapshot["a"].published_at, 3.0)
        self.assertEqual(snapshot["b"].status, "degraded")
        self.assertIs(bus.latest("a"), snapshot["a"])
        self.assertIsNone(bus.latest("missing"))

    def test_snapshot_is_a_copy(self):
        bus = HealthBus()
        bus.publish(HealthReport("a", "healthy", 1.0))
        snapshot = bus.snapshot()
        snapshot.pop("a")
        self.assertIsNotNone(bus.latest("a"))


class SlowSubscriberTests(unittest.TestCase):
    def test_slow_subscriber_does_not_block_publisher(self):
        bus = HealthBus()
        release = threading.Event()
        slow_started = threading.Event()

        def slow(report):
            slow_started.set()
            release.wait(timeout=5)

        bus.subscribe(slow)
        publish_thread = threading.Thread(
            target=lambda: bus.publish(HealthReport("s", "healthy", 1.0))
        )
        publish_thread.start()
        self.assertTrue(slow_started.wait(timeout=5))
        # The publisher must not wait for the slow subscriber to finish:
        # the publish thread completes while the subscriber is still
        # blocked on ``release``.
        publish_thread.join(timeout=2)
        self.assertFalse(publish_thread.is_alive())
        release.set()
        self.assertTrue(bus.wait_idle(timeout=5))

    def test_slow_subscriber_does_not_block_other_publishers(self):
        bus = HealthBus()
        release = threading.Event()
        slow_started = threading.Event()

        def slow(report):
            slow_started.set()
            release.wait(timeout=5)

        bus.subscribe(slow)
        # First publish triggers the slow subscriber.
        threading.Thread(
            target=lambda: bus.publish(HealthReport("s", "healthy", 1.0))
        ).start()
        self.assertTrue(slow_started.wait(timeout=5))
        # A second publisher from another thread must complete even
        # though the first subscriber callback is still running.
        done = threading.Event()

        def second_publish():
            bus.publish(HealthReport("s", "healthy", 2.0))
            done.set()

        threading.Thread(target=second_publish).start()
        self.assertTrue(done.wait(timeout=2))
        release.set()


class ThreadSafetyTests(unittest.TestCase):
    def test_concurrent_publishers_all_recorded(self):
        bus = HealthBus()
        received = []
        received_lock = threading.Lock()

        def subscriber(report):
            with received_lock:
                received.append(report)

        bus.subscribe(subscriber)
        count = 50
        barrier = threading.Barrier(count)

        def publish(i):
            barrier.wait(timeout=5)
            bus.publish(
                HealthReport(f"sub-{i % 5}", "healthy", time.time(), {"i": i})
            )

        threads = [threading.Thread(target=publish, args=(i,)) for i in range(count)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)
        self.assertEqual(len(received), count)
        snapshot = bus.snapshot()
        self.assertEqual(len(snapshot), 5)
        for report in snapshot.values():
            self.assertEqual(report.status, "healthy")


class ReportModelTests(unittest.TestCase):
    def test_arbitrary_data_survives_round_trip(self):
        payload = {
            "last_message_id": "m-42",
            "cursor": 17,
            "lag": 0.5,
            "nested": {"counts": [1, 2, 3], "flag": True},
            "none": None,
        }
        bus = HealthBus()
        received = []
        bus.subscribe(received.append)
        bus.publish(HealthReport("s", "degraded", 123.0, payload))
        self.assertEqual(received[0].data, payload)
        self.assertEqual(received[0].data["nested"]["counts"], [1, 2, 3])

    def test_unknown_status_is_preserved(self):
        report = HealthReport("s", "exploded", 1.0)
        self.assertEqual(report.status, "exploded")
        bus = HealthBus()
        received = []
        bus.subscribe(received.append)
        bus.publish(report)
        self.assertEqual(received[0].status, "exploded")

    def test_data_defaults_to_empty_dict(self):
        report = HealthReport("s", "healthy", 1.0)
        self.assertEqual(report.data, {})
        # Default factory must not be shared between instances.
        report.data["x"] = 1
        self.assertEqual(HealthReport("t", "healthy", 1.0).data, {})


class PublisherBaseTests(unittest.TestCase):
    def test_publish_builds_report_with_timestamp(self):
        bus = HealthBus()
        publisher = HealthPublisher(bus, "chat-consumer")
        before = time.time()
        report = publisher.publish("degraded", cursor=5, lag=0.2)
        after = time.time()
        self.assertEqual(report.subsystem, "chat-consumer")
        self.assertEqual(report.status, "degraded")
        self.assertTrue(before <= report.published_at <= after)
        self.assertEqual(report.data, {"cursor": 5, "lag": 0.2})
        self.assertIs(bus.latest("chat-consumer"), report)

    def test_heartbeat_publishes_healthy(self):
        bus = HealthBus()
        publisher = HealthPublisher(bus, "watchdog")
        before = time.time()
        report = publisher.heartbeat(last_seq=99)
        after = time.time()
        self.assertEqual(report.status, "healthy")
        self.assertEqual(report.subsystem, "watchdog")
        self.assertEqual(report.data, {"last_seq": 99})
        self.assertTrue(before <= report.published_at <= after)

    def test_publish_unknown_status_passes_through(self):
        bus = HealthBus()
        publisher = HealthPublisher(bus, "s")
        report = publisher.publish("exploded", detail="boom")
        self.assertEqual(report.status, "exploded")
        self.assertEqual(report.data, {"detail": "boom"})

    def test_publish_without_data(self):
        bus = HealthBus()
        publisher = HealthPublisher(bus, "s")
        report = publisher.publish("healthy")
        self.assertEqual(report.data, {})


if __name__ == "__main__":
    unittest.main()
