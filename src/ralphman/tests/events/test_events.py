#!/usr/bin/env python3
"""Unit tests for the pub/sub event bus (ralphman/events/bus.py).

Run with:  python -m unittest ralphman.tests.events.test_events -v
"""

import os
import queue
import sys
import threading
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import ralphman.events  # noqa: E402
events = ralphman.events  # noqa: F811


class EventBusTest(unittest.TestCase):
    def test_publish_delivers_to_subscriber(self):
        bus = events.EventBus()
        q = bus.subscribe("c1")
        bus.publish("c1", "message", {"content": "hi"})
        event = q.get(timeout=1)
        self.assertEqual(event["chatId"], "c1")
        self.assertEqual(event["type"], "message")
        self.assertEqual(event["payload"], {"content": "hi"})

    def test_subscribers_only_receive_their_own_chat(self):
        bus = events.EventBus()
        q1 = bus.subscribe("c1")
        q2 = bus.subscribe("c2")
        bus.publish("c1", "message", {"n": 1})
        self.assertEqual(q1.get(timeout=1)["payload"], {"n": 1})
        self.assertTrue(q2.empty())

    def test_multiple_subscribers_per_chat(self):
        bus = events.EventBus()
        q1 = bus.subscribe("c1")
        q2 = bus.subscribe("c1")
        self.assertEqual(bus.subscriber_count("c1"), 2)
        bus.publish("c1", "ping", {})
        self.assertEqual(q1.get(timeout=1)["type"], "ping")
        self.assertEqual(q2.get(timeout=1)["type"], "ping")

    def test_unsubscribe_removes_subscriber(self):
        bus = events.EventBus()
        q = bus.subscribe("c1")
        bus.unsubscribe("c1", q)
        self.assertEqual(bus.subscriber_count("c1"), 0)
        bus.publish("c1", "message", {})
        self.assertTrue(q.empty())

    def test_unsubscribe_is_idempotent(self):
        bus = events.EventBus()
        q = bus.subscribe("c1")
        bus.unsubscribe("c1", q)
        bus.unsubscribe("c1", q)  # must not raise
        bus.unsubscribe("nope", q)  # unknown chat must not raise

    def test_overflow_drops_the_slow_subscriber(self):
        bus = events.EventBus(max_queue_size=2)
        slow = bus.subscribe("c1")
        fast = bus.subscribe("c1")
        for i in range(5):
            bus.publish("c1", "message", {"i": i})
        # Both queues overflowed (maxsize=2) and were dropped: the bus must
        # never block the publisher. The slow subscriber is gone.
        self.assertEqual(bus.subscriber_count("c1"), 0)
        self.assertEqual(slow.qsize(), 2)
        self.assertEqual(fast.qsize(), 2)
        bus.publish("c1", "message", {"i": 99})
        self.assertEqual(slow.qsize(), 2)  # no longer subscribed

    def test_publish_to_chat_without_subscribers_is_noop(self):
        bus = events.EventBus()
        bus.publish("nobody", "message", {})  # must not raise

    def test_concurrent_publish_and_subscribe(self):
        bus = events.EventBus()
        errors = []

        def publisher():
            try:
                for i in range(200):
                    bus.publish("c1", "message", {"i": i})
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        def subscriber():
            try:
                q = bus.subscribe("c1")
                bus.unsubscribe("c1", q)
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [threading.Thread(target=publisher) for _ in range(3)]
        threads += [threading.Thread(target=subscriber) for _ in range(3)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=5)
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
