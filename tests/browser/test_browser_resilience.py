"""Browser pool resilience: healing, reaper wiring, retryable envelope.

Covers the resilience behaviours added around the browser runtime:

* the pool heals a dead shared driver (probe says disconnected, or a
  spawn hits a dead connection) and rebuilds it on the next acquire
  instead of serving the poisoned state forever, and discards free
  slots whose process died;
* a pooled process dying under ``new_context`` is discarded and the
  session acquire retries once — a raw connection-closed error never
  surfaces when a healthy retry is available;
* the tool boundary maps the connection-dead error family to the
  prescribed retryable envelope, never a raw Playwright traceback;
* the browser subsystem's own driver (``BrowserHeartbeatTicker``, a
  daemon thread of its own — never the scheduler thread, which a
  goal loop starves) drives the reapers periodically — rate-limited
  on the injected clock — and publishes the ``browser`` subsystem
  onto the health bus.

Fakes and the pool harness live in ``browser_resilience_helpers.py``
(the scheduler stand-in for the ticker tests, in
``browser_heartbeat_helpers.py``). Every external boundary is a fake:
processes and the Playwright driver, time (the shared clock seam).
No Playwright, browser, network, or filesystem access happens here
(the health-snapshot half lives in ``test_browser_health.py``).
"""

import sys
import threading
import time
import unittest
from pathlib import Path

# Both import roots must be live: this module's directory (for the
# shared fakes sibling) and ralphman/ (the server-style modules --
# scheduler, health -- import their siblings bare).
_TESTS_DIR = str(Path(__file__).resolve().parent)
if _TESTS_DIR not in sys.path:
    sys.path.insert(0, _TESTS_DIR)
_RALPHMAN_DIR = str(Path(__file__).resolve().parent.parent.parent
                 / "src" / "ralphman")
if _RALPHMAN_DIR not in sys.path:
    sys.path.insert(0, _RALPHMAN_DIR)

from ralphman.browser import runtime  # noqa: E402
from ralphman.browser.connhealth import (  # noqa: E402
    default_health_probe,
    is_connection_dead_error,
    process_alive,
)
from ralphman.browser.heartbeat import BrowserHeartbeatTicker  # noqa: E402
from ralphman.browser.session import SessionManager  # noqa: E402
from ralphman.browser.tools import BrowserTools  # noqa: E402
from ralphman.browser.types import BROWSER_UNHEALTHY_ERROR  # noqa: E402
from shared.testing import FakeClock  # noqa: E402

from browser_heartbeat_helpers import (  # noqa: E402
    BlockingLoopScheduler,
)
from browser_resilience_helpers import (  # noqa: E402
    ConnectionClosedError,
    FakePlaywright,
    FakeProcess,
    TargetClosedError,
    make_pool,
    _counter_id_factory,
)


# -- classifier --------------------------------------------------------------


class ConnHealthClassifierTests(unittest.TestCase):
    def test_dead_family_class_names_are_recognised(self):
        self.assertTrue(is_connection_dead_error(TargetClosedError("x")))
        self.assertTrue(is_connection_dead_error(ConnectionClosedError("x")))

    def test_message_markers_are_recognised(self):
        self.assertTrue(is_connection_dead_error(
            Exception("Error: Playwright connection closed")))
        self.assertTrue(is_connection_dead_error(
            RuntimeError("Target page, context or browser has been closed")))

    def test_unrelated_errors_are_not_dead_connections(self):
        self.assertFalse(is_connection_dead_error(ValueError("bad url")))
        self.assertFalse(is_connection_dead_error(None))


class ProbeHelperTests(unittest.TestCase):
    def test_driver_probe_reports_connection_state(self):
        self.assertTrue(default_health_probe(FakePlaywright(connected=True)))
        self.assertFalse(default_health_probe(FakePlaywright(connected=False)))

    def test_process_alive_is_advisory(self):
        proc = FakeProcess(1)
        self.assertTrue(process_alive(proc))
        proc.connected = False
        self.assertFalse(process_alive(proc))
        # A handle without the hook is assumed alive (never a blocker).
        self.assertTrue(process_alive(object()))


# -- driver / process healing -------------------------------------------------


class DriverHealingTests(unittest.TestCase):
    """A dead shared driver is rebuilt on the next acquire, not served."""

    def test_dead_driver_is_healed_on_acquire(self):
        first = FakePlaywright()
        drivers = [first]

        def driver_factory():
            # The first acquire gets ``first``; any later acquire (the
            # heal rebuild) gets a fresh connected driver.
            return drivers.pop(0) if drivers else FakePlaywright()

        pool, factory, clock, _ = make_pool(
            max_size=2, playwright_factory=driver_factory)
        proc = pool.acquire_process()
        self.assertEqual(pool.heal_count, 0)
        # Driver and pooled process both die underneath the warm pool.
        first.connected = False
        proc.connected = False
        # Return the slot: the next acquire finds no free slot (the
        # dead one is discarded), so it must rebuild the dead driver
        # and spawn a fresh process on the new one.
        pool.release_process(proc)
        fresh = pool.acquire_process(timeout=0.0)
        self.assertIsNot(fresh, proc)
        self.assertEqual(pool.heal_count, 1)
        self.assertEqual(first.stop_calls, 1)
        self.assertEqual(factory.launch_calls, 2)

    def test_spawn_hit_by_dead_driver_heals_and_retries_once(self):
        """A launch failing on a dead connection rebuilds the driver.

        The driver can die in ways the probe cannot see (killed from
        outside the process), so the spawn itself is the last line of
        defence: the dead driver is dropped, a fresh one is started,
        and the process is spawned once more — bounded to one retry.
        """
        dead = FakePlaywright()
        drivers = [dead]

        def driver_factory():
            return drivers.pop(0) if drivers else FakePlaywright()

        pool, factory, clock, _ = make_pool(
            max_size=2, playwright_factory=driver_factory)
        # The first launch hits a connection-closed error on the dead
        # driver; every later launch succeeds on the healed driver.
        real_launch = factory.__call__
        state = {"failed": False}

        def launch(playwright):
            if not state["failed"]:
                state["failed"] = True
                raise TargetClosedError("Playwright connection closed")
            return real_launch(playwright)

        pool._process_factory = launch
        proc = pool.acquire_process(timeout=0.0)
        self.assertIsNotNone(proc)
        self.assertTrue(proc.is_connected())
        self.assertEqual(dead.stop_calls, 1)
        self.assertEqual(pool.heal_count, 1)
        self.assertEqual(factory.launch_calls, 1)

    def test_spawn_retry_failure_surfaces(self):
        """If the retry also dies, the second error propagates."""
        drivers = [FakePlaywright(), FakePlaywright()]

        def driver_factory():
            return drivers.pop(0) if drivers else FakePlaywright()

        pool, factory, clock, _ = make_pool(
            playwright_factory=driver_factory)

        def always_dead(playwright):
            raise ConnectionClosedError("connection closed")

        pool._process_factory = always_dead
        with self.assertRaises(ConnectionClosedError):
            pool.acquire_process(timeout=0.0)
        self.assertEqual(pool.heal_count, 1)

    def test_unrelated_spawn_failure_does_not_heal(self):
        """A launch failing for a non-connection reason keeps its error."""
        pool, factory, clock, driver = make_pool()

        def launch(playwright):
            raise ValueError("disk full")

        pool._process_factory = launch
        with self.assertRaises(ValueError):
            pool.acquire_process(timeout=0.0)
        self.assertEqual(pool.heal_count, 0)
        self.assertEqual(driver.stop_calls, 0)

    def test_health_payload_marks_degraded_when_driver_dead(self):
        pool, factory, clock, playwright = make_pool()
        payload = pool.health_payload()
        self.assertFalse(payload["degraded"])
        pool.acquire_process()
        playwright.connected = False
        payload = pool.health_payload()
        self.assertTrue(payload["degraded"])
        self.assertFalse(payload["driver_alive"])
        for key in ("pool_size", "max_size", "active_leases",
                    "idle_ttl_seconds", "heal_count", "reap_count"):
            self.assertIn(key, payload)
        pool.shutdown()


class DeadProcessSlotTests(unittest.TestCase):
    """Free slots whose process died are discarded, freeing cap room."""

    def test_dead_free_slot_is_discarded_and_respawned(self):
        pool, factory, clock, _ = make_pool(max_size=1)
        proc = pool.acquire_process()
        pool.release_process(proc)
        # The Chromium process died while sitting idle in the pool.
        proc.connected = False
        fresh = pool.acquire_process(timeout=0.0)
        self.assertTrue(proc.closed)
        self.assertEqual(pool.reap_count, 1)
        self.assertEqual(factory.launch_calls, 2)
        self.assertIsNot(fresh, proc)
        pool.shutdown()

    def test_discard_process_removes_leased_slot_and_wakes(self):
        pool, factory, clock, _ = make_pool(max_size=1)
        proc = pool.acquire_process()
        pool.discard_process(proc)
        self.assertTrue(proc.closed)
        self.assertEqual(pool.active_leases, 0)
        self.assertEqual(pool.pool_size(), 0)
        fresh = pool.acquire_process(timeout=0.0)
        self.assertIsNot(fresh, proc)
        pool.shutdown()

    def test_discard_unknown_process_is_noop(self):
        pool, _, _, _ = make_pool()
        pool.discard_process(object())  # must not raise
        self.assertEqual(pool.reap_count, 0)
        pool.shutdown()


# -- session-level heal on new_context death -----------------------------------


class SessionHealTests(unittest.TestCase):
    """A process dying under new_context is discarded; acquire retries."""

    def _make_manager(self, clock=None):
        clock = clock if clock is not None else FakeClock(start=1000.0)
        pool, factory, _, _ = make_pool(clock=clock, max_size=2)
        manager = SessionManager(
            pool, clock=clock, lease_id_factory=_counter_id_factory(),
            ttl_seconds=100.0,
        )
        return manager, pool, factory, clock

    def test_dead_process_under_new_context_heals_and_retries(self):
        manager, pool, factory, clock = self._make_manager()
        # The only pooled process dies under new_context: the manager
        # must discard the slot (never hand it back as warm) and retry
        # once against a freshly spawned process — no raw connection
        # error surfaces.
        victim = pool.acquire_process(timeout=0.0)
        victim.new_context_raises = TargetClosedError(
            "Target page, context or browser has been closed")
        # Return the victim to the pool as a warm free slot; the
        # manager's next acquire hands out the dying slot, discards it,
        # and retries against a freshly spawned process.
        pool.release_process(victim)
        lease = manager.acquire("chat-a")
        self.assertIsNot(lease.extra["process"], victim)
        self.assertEqual(pool.reap_count, 1)
        self.assertTrue(victim.closed)
        self.assertIsNotNone(lease.context)

    def test_second_failure_surfaces_unchanged(self):
        manager, pool, factory, clock = self._make_manager()
        # Every process the pool can hand out dies under new_context;
        # the bounded retry (once) surfaces the second failure rather
        # than healing in a loop.
        first = pool.acquire_process(timeout=0.0)
        first.new_context_raises = TargetClosedError("connection closed")
        second = pool.acquire_process(timeout=0.0)
        second.new_context_raises = TargetClosedError("connection closed")
        pool.release_process(first)
        pool.release_process(second)
        with self.assertRaises(TargetClosedError):
            manager.acquire("chat-a")


# -- tool-level retryable envelope ---------------------------------------------


class FakePage:
    """Minimal fake page: goto either works or hits a queued death."""

    def __init__(self, context=None) -> None:
        self.url = "about:blank"
        self.title_text = "fake page"
        self.goto_raises: Exception | None = None

    def goto(self, url: str) -> None:
        if self.goto_raises is not None:
            raise self.goto_raises
        self.url = url

    def title(self) -> str:
        return self.title_text

    def evaluate(self, expression: str):
        return {
            "url": self.url, "title": self.title_text, "dialogs": [],
            "overlay": False, "forms": 0, "inputs": 0, "links": 0,
            "images": 0,
        }


class ToolEnvelopeTests(unittest.TestCase):
    def _make_tools(self):
        clock = FakeClock(start=1000.0)
        pool, factory, _, _ = make_pool(clock=clock, max_size=2)
        manager = SessionManager(
            pool, clock=clock, lease_id_factory=_counter_id_factory(),
            ttl_seconds=100.0,
        )
        tools = BrowserTools(
            manager, "chat-a", clock=clock, page_factory=FakePage)
        return tools, manager, pool, clock

    def test_navigate_connection_death_is_retryable_envelope(self):
        tools, manager, pool, clock = self._make_tools()
        result = tools.navigate("https://example.com")
        self.assertTrue(result.ok)
        # The lease's page dies under goto: the tool boundary must map
        # the connection-dead family to the retryable envelope.
        lease = manager.acquire("chat-a")
        page = lease.page
        page.goto_raises = TargetClosedError(
            "Target page, context or browser has been closed")
        failed = tools.navigate("https://example.com/next")
        self.assertFalse(failed.ok)
        self.assertTrue(failed.retryable)
        self.assertIn(BROWSER_UNHEALTHY_ERROR, failed.error)
        # Never a raw Playwright traceback string.
        self.assertNotIn("Traceback", failed.error)
        self.assertNotIn("TargetClosedError", failed.error)

    def test_unrelated_navigation_failure_keeps_generic_envelope(self):
        tools, manager, pool, clock = self._make_tools()
        result = tools.navigate("https://example.com")
        self.assertTrue(result.ok)
        lease = manager.acquire("chat-a")
        lease.page.goto_raises = ValueError("net::ERR_NAME_NOT_RESOLVED")
        failed = tools.navigate("https://example.com/next")
        self.assertFalse(failed.ok)
        self.assertIn("navigation failed", failed.error)


# -- driver wiring: the ticker's own thread drives the reapers --------------------


class MaintenanceTickTests(unittest.TestCase):
    """The browser ticker rate-limits reaping on the injected clock."""

    def setUp(self) -> None:
        self._saved = (runtime._shared_pool, runtime._shared_manager,
                       dict(runtime._shared_instances))

    def tearDown(self) -> None:
        runtime._shared_pool, runtime._shared_manager = self._saved[0], self._saved[1]
        runtime._shared_instances.clear()
        runtime._shared_instances.update(self._saved[2])

    def _install(self, clock, ttl: float = 30.0):
        pool, factory, _, _ = make_pool(
            clock=clock, max_size=2, idle_ttl_seconds=ttl)
        manager = SessionManager(
            pool, clock=clock, lease_id_factory=_counter_id_factory(),
            ttl_seconds=10.0,
        )
        runtime.install_browser_runtime(pool, manager)
        return pool, manager

    def test_tick_reaps_lapsed_leases_and_idle_processes(self):
        clock = FakeClock(start=1000.0)
        pool, manager = self._install(clock)
        hook = BrowserHeartbeatTicker(clock=clock, interval=60.0)
        manager.acquire("chat-a")
        proc = pool.acquire_process(timeout=0.0)
        pool.release_process(proc)
        hook.tick()  # first tick runs immediately
        self.assertEqual(hook.last_result.get("leases_reaped", -1), 0)
        self.assertEqual(hook.last_result.get("idle_reaped", -1), 0)
        # Lapse the lease and let the process go idle.
        clock.advance(11.0)
        clock.advance(31.0)
        hook.tick()  # rate-limited: not yet a minute since the last tick
        self.assertEqual(hook.last_result.get("idle_reaped", -1), 0)
        clock.advance(20.0)
        hook.tick()  # now past the interval: both reapers run
        self.assertGreaterEqual(hook.last_result["leases_reaped"], 1)
        self.assertGreaterEqual(hook.last_result["idle_reaped"], 1)

    def test_no_browser_state_means_no_work(self):
        clock = FakeClock(start=1000.0)
        runtime._shared_pool = None
        runtime._shared_manager = None
        hook = BrowserHeartbeatTicker(clock=clock, interval=60.0)
        hook.tick()  # must not raise; nothing was built
        self.assertEqual(hook.last_result, {})

    def test_ticker_thread_survives_a_raising_tick(self):
        """The ticker loop keeps going when a tick raises — a dead
        driver would present as a wedged subsystem with no publisher."""
        clock = FakeClock(start=1000.0)
        self._install(clock)
        ticker = BrowserHeartbeatTicker(clock=clock, interval=60.0)
        calls = []
        original = ticker.tick

        def flaky():
            calls.append(1)
            if len(calls) == 1:
                raise RuntimeError("tick exploded")
            original()

        ticker.tick = flaky
        ticker.start()
        try:
            deadline = time.monotonic() + 2.0
            while len(calls) < 2:
                if time.monotonic() >= deadline:
                    self.fail("ticker never ran a second tick")
                time.sleep(0.005)
            thread = ticker._thread
            self.assertTrue(thread.is_alive())
        finally:
            ticker.stop()
        self.assertFalse(thread.is_alive())

    def test_scheduler_thread_blocked_on_a_loop_keeps_the_ticker_published(self):
        """With the scheduler thread blocked in a goal loop (the exact
        starvation the old maintenance hook suffered), the ticker keeps
        publishing: the heartbeat report's timestamp advances."""
        clock = FakeClock(start=1000.0)
        self._install(clock)
        bus = self._bus()
        release = threading.Event()
        scheduler = BlockingLoopScheduler(release)
        scheduler.start()
        ticker = BrowserHeartbeatTicker(
            clock=clock, interval=60.0, tick_interval=60.0,
            health_bus=bus, scheduler=scheduler)
        ticker.start()
        try:
            first = self._await_report(bus)
            self.assertTrue(scheduler.loop_busy)
            self.assertEqual(scheduler.current_card_id, "card-1")
            # Republish while the scheduler thread stays blocked.
            ticker.tick()
            bus.wait_idle(timeout=2.0)
            second = self._await_report(bus)
            self.assertGreater(second.published_at, first.published_at)
            self.assertTrue(second.data["scheduler_busy"])
            self.assertEqual(second.data["current_card_id"], "card-1")
        finally:
            release.set()
            scheduler.stop(timeout=2.0)
            ticker.stop()

    def _await_report(self, bus):
        deadline = time.monotonic() + 2.0
        report = None
        while report is None:
            report = bus.latest("browser")
            if report is None and time.monotonic() >= deadline:
                self.fail("browser heartbeat never reached the bus")
            time.sleep(0.005)
        return report

    @staticmethod
    def _bus():
        try:
            from ralphman.health.bus import HealthBus
        except ImportError:
            from health.bus import HealthBus
        return HealthBus()



if __name__ == "__main__":
    unittest.main()
