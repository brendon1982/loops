"""The ``browser`` subsystem in the health snapshot.

Covers the host-facing half of the browser resilience work: the
maintenance hook publishes the ``browser`` subsystem onto the health
bus, and an aggregator fed by that bus carries it into the snapshot
served by ``/api/health`` — with the informative payload keys and a
``degraded`` status surfacing while the pool is unhealthy (dead
driver) or nothing has been built yet (lazy runtime).

Every boundary is a fake: processes and the Playwright driver via
factories, time via the shared clock seam (``FakeClock``); the bus is
a real in-memory ``HealthBus`` + ``HealthAggregator``. No browser, no
network, no filesystem access happens in this module.
"""

import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
# ralphman/ itself joins sys.path: the health modules import their
# siblings bare under the server-style layout, so both roots must be
# importable (same dual-import pattern as ralphman/tests).
_RALPHMAN_DIR = Path(__file__).resolve().parent.parent / "ralphman"
if str(_RALPHMAN_DIR) not in sys.path:
    sys.path.insert(0, str(_RALPHMAN_DIR))

from ralphman.browser import runtime  # noqa: E402
from ralphman.browser.maintenance import BrowserHostMaintenance  # noqa: E402
from ralphman.browser.session import SessionManager  # noqa: E402
from tests.test_browser_resilience import (  # noqa: E402
    _counter_id_factory,
    make_pool,
)
from shared.testing import FakeClock  # noqa: E402


class HealthSnapshotTests(unittest.TestCase):
    def setUp(self) -> None:
        self._saved = (runtime._shared_pool, runtime._shared_manager,
                       dict(runtime._shared_instances))

    def tearDown(self) -> None:
        runtime._shared_pool, runtime._shared_manager = self._saved[0], self._saved[1]
        runtime._shared_instances.clear()
        runtime._shared_instances.update(self._saved[2])

    def _snapshot(self, hook, bus) -> dict:
        try:
            from ralphman.health.aggregator import HealthAggregator
        except ImportError:
            from health.aggregator import HealthAggregator
        aggregator = HealthAggregator(bus)
        hook._health_bus = bus
        hook()
        # The bus may dispatch on a worker thread; give the aggregator
        # a moment to record the report.
        deadline = time.monotonic() + 2.0
        while "browser" not in aggregator.snapshot()["subsystems"]:
            if time.monotonic() >= deadline:
                self.fail("browser subsystem never reached the aggregator")
            time.sleep(0.005)
        return aggregator.snapshot()

    def _bus(self):
        try:
            from ralphman.health.bus import HealthBus
        except ImportError:
            from health.bus import HealthBus
        return HealthBus()

    def test_snapshot_carries_browser_payload_when_unbuilt(self):
        clock = FakeClock(start=1000.0)
        runtime._shared_pool = None
        runtime._shared_manager = None
        snapshot = self._snapshot(
            BrowserHostMaintenance(clock=clock), self._bus())
        browser = snapshot["subsystems"]["browser"]
        self.assertEqual(browser["status"], "healthy")
        self.assertFalse(browser["data"]["degraded"])
        self.assertFalse(browser["data"]["built"])

    def test_snapshot_payload_keys_and_healthy_status(self):
        clock = FakeClock(start=1000.0)
        pool, factory, _, _ = self._install_pool(clock)
        pool.acquire_process(timeout=0.0)
        snapshot = self._snapshot(
            BrowserHostMaintenance(clock=clock), self._bus())
        browser = snapshot["subsystems"]["browser"]
        self.assertEqual(browser["status"], "healthy")
        data = browser["data"]
        for key in ("pool_size", "max_size", "active_leases",
                    "idle_ttl_seconds", "heal_count", "reap_count",
                    "ttl_seconds", "degraded"):
            self.assertIn(key, data)

    def test_snapshot_degraded_when_driver_dead(self):
        clock = FakeClock(start=1000.0)
        pool, factory, _, playwright = self._install_pool(clock)
        pool.acquire_process(timeout=0.0)
        playwright.connected = False
        snapshot = self._snapshot(
            BrowserHostMaintenance(clock=clock), self._bus())
        browser = snapshot["subsystems"]["browser"]
        self.assertEqual(browser["status"], "degraded")
        self.assertTrue(browser["data"]["degraded"])

    def _install_pool(self, clock):
        pool, factory, _, playwright = make_pool(clock=clock, max_size=2)
        manager = SessionManager(
            pool, clock=clock, lease_id_factory=_counter_id_factory(),
            ttl_seconds=10.0,
        )
        runtime.install_browser_runtime(pool, manager)
        return pool, factory, clock, playwright


if __name__ == "__main__":
    unittest.main()
