#!/usr/bin/env python3
"""Endpoint tests for ``GET /api/health``.

Covers: the snapshot is returned verbatim from the aggregator's
in-memory state (including arbitrary ``data`` keys), the empty /
absent-aggregator case degrades gracefully, and the endpoint module
imports no consumer modules (the core design constraint: the endpoint
reads only the aggregator, never individual subsystems).

Follows the ``test_events_api.py`` harness pattern: a real
``ThreadingHTTPServer`` over ``RalphManHandler``.

Run with:  python -m unittest ralphman.tests.health.test_health_api -v
"""

from __future__ import annotations

import ast
import json
import os
import sys
import threading
import unittest
import urllib.request

sys_path_hack = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..")
sys.path.insert(0, sys_path_hack)
sys.path.insert(0, os.path.dirname(sys_path_hack))  # repo root, for shared/

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import paths  # noqa: E402
import server  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from server_helpers import TEST_POLL_INTERVAL  # noqa: E402

try:
    from ralphman.health.aggregator import HealthAggregator
    from ralphman.health.bus import HealthBus
    from ralphman.health.report import HealthReport
except ImportError:  # running with ralphman/ itself on sys.path
    from health.aggregator import HealthAggregator
    from health.bus import HealthBus
    from health.report import HealthReport


class HealthApiTest(unittest.TestCase):
    """HTTP-level tests for /api/health."""

    @classmethod
    def setUpClass(cls):
        cls.httpd = server.RalphManServer(
            ("127.0.0.1", 0), server.RalphManHandler)
        cls.thread = threading.Thread(
            target=cls.httpd.serve_forever,
            kwargs={"poll_interval": TEST_POLL_INTERVAL},
            daemon=True)
        cls.thread.start()
        cls.base = "http://127.0.0.1:%d" % cls.httpd.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(timeout=5)

    def setUp(self):
        self._orig_aggregator = paths.health_aggregator
        paths.health_aggregator = None

    def tearDown(self):
        paths.health_aggregator = self._orig_aggregator

    # -- helpers -------------------------------------------------------------

    def _get(self, path: str):
        with urllib.request.urlopen(self.base + path) as resp:
            self.assertEqual(resp.status, 200)
            return json.loads(resp.read().decode("utf-8"))

    def _install(self, aggregator):
        paths.health_aggregator = aggregator

    # -- snapshot shape -------------------------------------------------------

    def test_returns_aggregator_snapshot(self):
        bus = HealthBus()
        # A fake clock keeps the report fresh: the aggregator's
        # staleness check compares published_at against its own clock.
        agg = HealthAggregator(bus, stale_after=120.0, now=lambda: 100.0)
        bus.publish(HealthReport("chat-consumer", "healthy", 100.0,
                                 {"cursor": 7}))
        self._install(agg)
        body = self._get("/api/health")
        self.assertEqual(body["status"], "healthy")
        self.assertIn("generated_at", body)
        subs = body["subsystems"]
        self.assertEqual(set(subs), {"chat-consumer"})
        self.assertEqual(subs["chat-consumer"]["status"], "healthy")
        self.assertEqual(subs["chat-consumer"]["published_at"], 100.0)
        self.assertFalse(subs["chat-consumer"]["stale"])
        self.assertEqual(subs["chat-consumer"]["stale_threshold"], 120.0)
        self.assertEqual(subs["chat-consumer"]["effective_status"], "healthy")

    def test_arbitrary_data_keys_rendered_generically(self):
        # The response shape must carry the arbitrary data dict verbatim
        # so a frontend can render a key-value table per subsystem
        # without hardcoding each subsystem's fields.
        bus = HealthBus()
        agg = HealthAggregator(bus, now=lambda: 200.0)
        payload = {"last_message_id": "m-42", "lag": 0.5,
                   "nested": {"counts": [1, 2, 3]}}
        bus.publish(HealthReport("watchdog", "degraded", 200.0, payload))
        self._install(agg)
        body = self._get("/api/health")
        self.assertEqual(body["status"], "degraded")
        self.assertEqual(body["subsystems"]["watchdog"]["data"], payload)

    def test_stale_subsystem_surfaced_as_wedged(self):
        bus = HealthBus()
        agg = HealthAggregator(bus, stale_after=10.0, now=lambda: 1000.0)
        bus.publish(HealthReport("consumer", "healthy", 900.0))
        self._install(agg)
        body = self._get("/api/health")
        self.assertEqual(body["status"], "wedged")
        view = body["subsystems"]["consumer"]
        self.assertTrue(view["stale"])
        self.assertEqual(view["stale_threshold"], 10.0)
        self.assertEqual(view["effective_status"], "wedged")

    # -- empty / absent aggregator -------------------------------------------

    def test_empty_snapshot_handled_gracefully(self):
        self._install(HealthAggregator(HealthBus()))
        body = self._get("/api/health")
        self.assertEqual(body["status"], "healthy")
        self.assertEqual(body["subsystems"], {})

    def test_absent_aggregator_degrades_gracefully(self):
        # No aggregator built yet: an empty snapshot, not a 500.
        self._install(None)
        body = self._get("/api/health")
        self.assertEqual(body["status"], "healthy")
        self.assertEqual(body["subsystems"], {})


class EndpointImportConstraintTest(unittest.TestCase):
    """The endpoint module must import no consumer modules.

    Core design constraint: the endpoint reads only the aggregator's
    in-memory state — it must never import or call into individual
    subsystems.
    """

    #: Module names (top-level or dotted) that count as subsystem
    #: imports. The endpoint may import ``paths`` and stdlib only.
    FORBIDDEN = {
        "chat_consumer", "pipeline_consumer", "watch_dispatcher",
        "consumer_watchdog", "coordinator", "scheduler", "scheduler_service",
        "log_exporter", "events_log", "board_store", "chats",
    }

    def test_no_consumer_module_imports(self):
        module_path = os.path.join(sys_path_hack, "health_api.py")
        with open(module_path, encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    imported.add(node.module)
        for name in imported:
            root = name.split(".")[0]
            self.assertNotIn(
                root, self.FORBIDDEN,
                "health_api must not import subsystem module %r — the "
                "endpoint reads only the aggregator's in-memory state" % name)


if __name__ == "__main__":
    unittest.main()
