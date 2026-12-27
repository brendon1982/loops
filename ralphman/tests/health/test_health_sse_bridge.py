#!/usr/bin/env python3
"""Tests for the health SSE bridge (``ralphman/health/bridge.py``).

Covers the bridge from a health-bus publish to an SSE ``health``-
channel subscriber: the lightweight ``health_updated`` payload (status
only, never the arbitrary ``data`` blob), the ``health`` channel's
validation in ``sse.validate_sse_channel``, and the end-to-end frame a
real ``sse.serve_sse`` handler writes. Also covers the aggregator's
observer seam (the bridge's registration point) and the lazy wiring in
``scheduler_service.get_health_aggregator``.

The handler is exercised directly with the ``FakeHandler`` double (no
socket), following the ``test_sse.py`` pattern. Paths are snapshotted
and restored; no test touches the real ``ralphman/data/`` directory.

Run with:  python -m pytest ralphman/tests/health/test_health_sse_bridge.py
"""

import json
import os
import sys
import threading
import time
import unittest

sys_path_hack = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..")
# Inserted last (like conftest does): the parent dir must not shadow an
# installed ralphman package with loose ralphman/ modules.
sys.path.append(sys_path_hack)

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import events as event_bus_module  # noqa: E402
import paths  # noqa: E402
import sse  # noqa: E402

try:  # package-qualified import (parent dir on sys.path)
    from ralphman.health.aggregator import HealthAggregator
    from ralphman.health import bridge as health_bridge_module
    from ralphman.health.bridge import (
        HEALTH_CHANNEL,
        HEALTH_UPDATED_EVENT,
        install_sse_bridge,
        publish_updated,
        summary_payload,
    )
    from ralphman.health.bus import HealthBus, HealthPublisher
    from ralphman.health.report import HealthReport
except ImportError:  # running with ralphman/ itself on sys.path
    from health import bridge as health_bridge_module
    from health.aggregator import HealthAggregator
    from health.bridge import (
        HEALTH_CHANNEL,
        HEALTH_UPDATED_EVENT,
        install_sse_bridge,
        publish_updated,
        summary_payload,
    )
    from health.bus import HealthBus, HealthPublisher
    from health.report import HealthReport

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from event_wait_helpers import (  # noqa: E402
    collect_events_until,
    subscribe_with_queue,
    wait_for_frames,
)
from sse_handler_helpers import FakeHandler, FakeWFile  # noqa: E402,F401


def _report(subsystem="watch-dispatcher", status="healthy", **data):
    return HealthReport(subsystem=subsystem, status=status,
                        published_at=time.time(), data=dict(data))


class SummaryPayloadTest(unittest.TestCase):
    def test_payload_is_status_only(self):
        # The signal carries the subsystem and its status — never the
        # arbitrary data blob; the client refetches the full snapshot.
        report = _report(backlog=12, queue_depth=3)
        payload = summary_payload(report)
        self.assertEqual(payload, {"subsystem": "watch-dispatcher",
                                   "status": "healthy"})
        self.assertNotIn("backlog", json.dumps(payload))
        self.assertNotIn("queue_depth", json.dumps(payload))


class PublishUpdatedTest(unittest.TestCase):
    def test_publish_lands_on_the_health_channel(self):
        # Every report reaches a health-channel subscriber as one
        # health_updated event carrying the lightweight payload.
        queue_ = event_bus_module.bus.subscribe(HEALTH_CHANNEL)
        self.addCleanup(event_bus_module.bus.unsubscribe,
                        HEALTH_CHANNEL, queue_)
        publish_updated(_report(status="degraded"), event_bus_module.bus)
        events = collect_events_until(queue_, expected=1)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["type"], HEALTH_UPDATED_EVENT)
        self.assertEqual(events[0]["payload"],
                         {"subsystem": "watch-dispatcher",
                          "status": "degraded"})

    def test_publish_failure_is_swallowed_and_logged(self):
        # The bridge is best-effort: a broken SSE bus is logged at debug
        # and never propagates to the publishing subsystem.
        class BrokenBus:
            def publish(self, *args, **kwargs):
                raise RuntimeError("bus exploded")

        # The logger name depends on which import path the module was
        # loaded under (``health.bridge`` vs ``ralphman.health.bridge``);
        # capture the module's own logger instead of hardcoding it.
        with self.assertLogs(health_bridge_module.logger,
                             level="DEBUG") as captured:
            publish_updated(_report(), BrokenBus())
        self.assertTrue(any("health_updated" in line
                            for line in captured.output))


class AggregatorObserverTest(unittest.TestCase):
    def test_observer_sees_every_published_report(self):
        # The bridge's seam: a bus publish runs every registered
        # aggregator observer with the raw report, on the dispatch
        # thread, after the report is stored.
        bus = HealthBus()
        aggregator = HealthAggregator(bus)
        seen = []
        aggregator.add_observer(seen.append)
        publisher = HealthPublisher(bus, "consumer-x")
        publisher.heartbeat(backlog=7)
        self.assertTrue(bus.wait_idle(timeout=5.0))
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0].subsystem, "consumer-x")
        self.assertEqual(seen[0].data, {"backlog": 7})

    def test_failing_observer_does_not_break_the_aggregator(self):
        bus = HealthBus()
        aggregator = HealthAggregator(bus)
        aggregator.add_observer(lambda report: (_ for _ in ()).throw(
            RuntimeError("observer exploded")))
        good = []
        aggregator.add_observer(good.append)
        HealthPublisher(bus, "consumer-y").publish("healthy")
        self.assertTrue(bus.wait_idle(timeout=5.0))
        # The good observer still ran and the snapshot is unaffected.
        self.assertEqual(len(good), 1)
        self.assertIn("consumer-y", aggregator.snapshot()["subsystems"])

    def test_remove_observer_is_idempotent(self):
        bus = HealthBus()
        aggregator = HealthAggregator(bus)
        callback = lambda report: None  # noqa: E731
        aggregator.add_observer(callback)
        aggregator.remove_observer(callback)
        aggregator.remove_observer(callback)


class SseChannelValidationTest(unittest.TestCase):
    def test_health_channel_is_valid(self):
        # ``health`` is always valid, like ``board`` and ``chats``.
        handler = FakeHandler("/api/events?channel=%s" % HEALTH_CHANNEL)
        self.assertTrue(sse.validate_sse_channel(handler, HEALTH_CHANNEL))
        self.assertIsNone(handler.error_status)


class HealthChannelEndToEndTest(unittest.TestCase):
    """A published report reaches a real SSE handler's stream."""

    def setUp(self):
        self._saved_heartbeat = sse.SSE_HEARTBEAT_SECONDS
        sse.SSE_HEARTBEAT_SECONDS = 0.05
        sse.sse_shutdown.clear()

    def tearDown(self):
        sse.sse_shutdown.set()
        sse.SSE_HEARTBEAT_SECONDS = self._saved_heartbeat

    def test_published_report_reaches_a_health_subscriber(self):
        bus = HealthBus()
        aggregator = HealthAggregator(bus)
        install_sse_bridge(aggregator, event_bus_module.bus)

        wfile = FakeWFile()
        handler = FakeHandler("/api/events?channel=%s" % HEALTH_CHANNEL, wfile)
        thread = threading.Thread(target=sse.serve_sse, args=(handler,),
                                  daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5.0)

        # Subscribe before publishing so the event cannot slip past.
        queue_ = subscribe_with_queue(HEALTH_CHANNEL, self.addCleanup)
        publisher = HealthPublisher(bus, "coordinator")
        publisher.publish("degraded", backlog=4)

        events = collect_events_until(queue_, expected=1)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["type"], HEALTH_UPDATED_EVENT)
        self.assertEqual(events[0]["payload"],
                         {"subsystem": "coordinator", "status": "degraded"})
        # The handler wrote the frame: event type and lightweight data.
        self.assertTrue(wait_for_frames(wfile, [b"health_updated",
                                                b'"status": "degraded"']))
        frame = wfile.getvalue().decode("utf-8")
        self.assertIn("event: %s" % HEALTH_UPDATED_EVENT, frame)
        # The payload is the lightweight signal, not a data blob.
        self.assertNotIn("backlog", frame)


class GetHealthAggregatorWiringTest(unittest.TestCase):
    """The lazily-built module aggregator carries the SSE bridge."""

    def setUp(self):
        self._orig = {name: getattr(paths, name)
                      for name in ("health_bus", "health_aggregator")}
        paths.health_bus = None
        paths.health_aggregator = None

    def tearDown(self):
        for name, value in self._orig.items():
            setattr(paths, name, value)

    def test_get_health_aggregator_installs_the_bridge(self):
        import scheduler_service
        # Subscribe on the SAME bus object the services module publishes
        # on. ``scheduler_service.services`` binds the package-
        # qualified ``ralphman.events`` (its dual-path import prefers
        # it), which under a mixed import setup is a DIFFERENT module
        # object than the top-level ``events`` imported at the top of
        # this file — the twin-module pattern documented in
        # coordinator_helpers. Using the services module's own binding
        # keeps the test correct under either import layout.
        services_module = sys.modules["scheduler_service.services"]
        services_bus = services_module.event_bus_module.bus
        queue_ = services_bus.subscribe(HEALTH_CHANNEL)
        self.addCleanup(services_bus.unsubscribe, HEALTH_CHANNEL, queue_)
        aggregator = scheduler_service.get_health_aggregator()
        publisher = HealthPublisher(paths.health_bus, "chat-consumer")
        publisher.heartbeat()
        events = collect_events_until(queue_, expected=1)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["type"], HEALTH_UPDATED_EVENT)
        self.assertEqual(events[0]["payload"]["subsystem"], "chat-consumer")
        self.assertIsNotNone(aggregator.snapshot())


if __name__ == "__main__":
    unittest.main()
