"""Unit tests for :mod:`ralphman.browser.pool` with fake boundaries.

Every external boundary is a fake: process creation (via the
``process_factory`` seam) and time (via the shared clock seam —
``FakeClock`` from ``shared/testing.py``). No Playwright, no browser,
no network, no filesystem access happens in this module.
"""

import sys
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from ralphman.browser.pool import (  # noqa: E402
    BrowserPool,
    PoolExhausted,
)
from ralphman.shared.clock import RealClock  # noqa: E402
from ralphman.shared.testing import FakeClock  # noqa: E402


def _spin_until(predicate, timeout: float = 2.0) -> None:
    """Block (in real time, briefly) until ``predicate()`` is true.

    Used only to synchronise the test with a background waiter thread;
    the virtual-time assertions still go through the FakeClock.
    """
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() >= deadline:
            raise AssertionError("condition not met within %.1fs" % timeout)
        time.sleep(0.001)


class FakeProcess:
    """Stand-in for a warm Chromium process handle."""

    def __init__(self, index: int) -> None:
        self.index = index
        self.closed = False

    def close(self) -> None:
        self.closed = True


class FakeProcessFactory:
    """``process_factory`` seam: hands out numbered fake processes."""

    def __init__(self) -> None:
        self.created: list[FakeProcess] = []
        self.launch_calls = 0

    def __call__(self, playwright) -> FakeProcess:
        self.launch_calls += 1
        proc = FakeProcess(self.launch_calls)
        self.created.append(proc)
        return proc


class FakePlaywright:
    """Stand-in for the shared Playwright driver instance."""

    def __init__(self, connected: bool = True) -> None:
        self.stop_calls = 0
        self.connected = connected

    def is_connected(self) -> bool:
        return self.connected

    def stop(self) -> None:
        self.stop_calls += 1


class _AcquireThread(threading.Thread):
    """Background thread that calls ``acquire_process`` and records
    the process it got back (or the exception it hit)."""

    def __init__(self, pool: BrowserPool, timeout: float = 5.0) -> None:
        super().__init__(daemon=True)
        self.pool = pool
        self.timeout = timeout
        self.result: object = None
        self.error: object = None
        #: Set once the acquire call has definitely started, so the
        #: test knows the waiter is (or is about to be) parked and a
        #: release from the main thread cannot be missed.
        self.started = threading.Event()

    def run(self) -> None:
        try:
            # Signal after the call starts so the test knows the
            # waiter is (or is about to be) inside ``acquire_process``.
            self.started.set()
            self.result = self.pool.acquire_process(timeout=self.timeout)
        except Exception as exc:  # recorded for the test assertion
            self.error = exc

    def join_and_result(self, timeout: float = 5.0):
        self.join(timeout)
        if self.is_alive():
            raise AssertionError("acquire thread did not finish in time")
        if self.error is not None:
            raise self.error
        return self.result


def make_pool(**kwargs) -> tuple[BrowserPool, FakeProcessFactory, FakeClock, FakePlaywright]:
    """Build a pool wired entirely to fakes."""
    clock = FakeClock(start=1000.0)
    factory = FakeProcessFactory()
    playwright = FakePlaywright()
    pool = BrowserPool(
        process_factory=factory,
        playwright_factory=lambda: playwright,
        clock=clock,
        **kwargs,
    )
    return pool, factory, clock, playwright


class LazySpawnTests(unittest.TestCase):
    """Nothing launches until the first acquire."""

    def test_no_spawn_at_construction(self):
        pool, factory, clock, _ = make_pool()
        self.assertEqual(pool.pool_size(), 0)
        self.assertEqual(factory.launch_calls, 0)
        pool.shutdown()

    def test_first_acquire_spawns_and_starts_driver_once(self):
        pool, factory, clock, playwright = make_pool(max_size=2)
        proc = pool.acquire_process()
        self.assertIs(proc, factory.created[0])
        self.assertEqual(factory.launch_calls, 1)
        # A second acquire reuses... no, spawns another (nothing idle),
        # but the Playwright driver is started only once.
        proc2 = pool.acquire_process()
        self.assertEqual(factory.launch_calls, 2)
        self.assertEqual(playwright.stop_calls, 0)
        pool.release_process(proc)
        pool.release_process(proc2)
        pool.shutdown()


class CapEnforcementTests(unittest.TestCase):
    """max_size is the memory guard."""

    def test_pool_never_exceeds_max_size(self):
        pool, factory, _, _ = make_pool(max_size=2)
        p1 = pool.acquire_process()
        p2 = pool.acquire_process()
        # A third acquire at cap with everything leased fails without
        # spawning a third process: the cap of 2 holds.
        with self.assertRaises(PoolExhausted):
            pool.acquire_process(timeout=0.0)
        self.assertLessEqual(pool.pool_size(), 2)
        self.assertEqual(factory.launch_calls, 2)
        pool.release_process(p1)
        pool.release_process(p2)
        pool.shutdown()

    def test_default_max_size_is_small(self):
        self.assertLessEqual(BrowserPool().max_size, 4)

    def test_max_size_must_be_positive(self):
        with self.assertRaises(ValueError):
            BrowserPool(max_size=0)


class ExhaustedWaitTests(unittest.TestCase):
    """At cap with everything leased: bounded wait, then retryable error."""

    def test_raises_pool_exhausted_with_active_lease_count(self):
        pool, factory, clock, _ = make_pool(max_size=2)
        pool.acquire_process()
        pool.acquire_process()

        # The bound lives on the pool's clock, so virtual time is
        # what must expire: a watcher keeps advancing the clock while
        # the acquire is parked, so the 0.5 deadline always passes no
        # matter when the acquire starts. The acquire must still raise
        # the retryable exhaustion error carrying the lease count -- a
        # wake does not extend the wait. (The watcher never releases:
        # a release would legitimately hand the slot back before the
        # deadline.)
        keep_going = threading.Event()

        def _advance_watch() -> None:
            while not keep_going.is_set():
                clock.advance(0.1)
                time.sleep(0.001)

        watcher = threading.Thread(target=_advance_watch, daemon=True)
        watcher.start()
        try:
            with self.assertRaises(PoolExhausted) as ctx:
                pool.acquire_process(timeout=0.5)
        finally:
            keep_going.set()
        watcher.join(timeout=2.0)
        self.assertEqual(ctx.exception.active_leases, 2)
        self.assertIn("pool exhausted", str(ctx.exception))
        self.assertIn("2 leases active", str(ctx.exception))
        self.assertGreaterEqual(clock.now(), 1005.0)
        pool.shutdown()

    def test_wait_is_real_time_bounded_when_no_wakes_arrive(self):
        """Production clock, no wakes: the wait still expires on its
        own bound (real time), never blocking unboundedly."""
        pool = BrowserPool(
            max_size=1,
            process_factory=FakeProcessFactory(),
            playwright_factory=lambda: FakePlaywright(),
            clock=RealClock(),
        )
        pool.acquire_process()
        started = time.monotonic()
        with self.assertRaises(PoolExhausted):
            pool.acquire_process(timeout=0.3)
        elapsed = time.monotonic() - started
        self.assertGreaterEqual(elapsed, 0.25)
        self.assertLess(elapsed, 3.0)
        pool.shutdown()

    def test_zero_timeout_does_not_block(self):
        pool, _, _, _ = make_pool(max_size=1)
        pool.acquire_process()
        with self.assertRaises(PoolExhausted):
            pool.acquire_process(timeout=0.0)
        pool.shutdown()

    def test_wait_succeeds_when_a_release_arrives(self):
        """A release during the wait lets the acquire proceed instead
        of raising (driven through the FakeClock wake event)."""
        pool, factory, clock, _ = make_pool(max_size=1)
        proc = pool.acquire_process()
        waiter = _AcquireThread(pool)
        waiter.start()
        # Once the acquire call has started, the waiter is parked (or
        # about to park) on the pool's wait condition; the release
        # notifies it and the reacquire proceeds.
        _spin_until(lambda: waiter.started.is_set(), timeout=2.0)
        pool.release_process(proc)
        reacquired = waiter.join_and_result(timeout=5.0)
        self.assertIs(reacquired, proc)
        pool.release_process(reacquired)
        pool.shutdown()


class ReleaseTests(unittest.TestCase):
    """Release returns a process to availability and wakes waiters."""

    def test_released_process_is_reacquirable(self):
        pool, factory, _, _ = make_pool(max_size=1)
        proc = pool.acquire_process()
        self.assertEqual(pool.active_leases, 1)
        pool.release_process(proc)
        self.assertEqual(pool.active_leases, 0)
        again = pool.acquire_process(timeout=0.0)
        # The same warm process came back — that is the point of pooling.
        self.assertIs(again, proc)
        pool.release_process(again)
        pool.shutdown()

    def test_release_unknown_process_is_noop(self):
        pool, _, _, _ = make_pool(max_size=1)
        pool.release_process(object())  # must not raise
        self.assertEqual(pool.active_leases, 0)
        pool.shutdown()


class ReaperTests(unittest.TestCase):
    """Idle reaping is deterministic on the injected clock."""

    def test_reaper_closes_idle_processes_on_clock_advance(self):
        pool, factory, clock, _ = make_pool(
            max_size=2, idle_ttl_seconds=60.0
        )
        p1 = pool.acquire_process()
        clock.advance(30.0)
        p2 = pool.acquire_process()
        pool.release_process(p1)
        pool.release_process(p2)
        # Not yet idle long enough.
        clock.advance(59.0)
        self.assertEqual(pool.reap_idle(), 0)
        self.assertFalse(p1.closed)
        # Past the TTL: both idle processes are closed and counted out.
        clock.advance(1.0)
        self.assertEqual(pool.reap_idle(), 2)
        self.assertTrue(p1.closed)
        self.assertTrue(p2.closed)
        self.assertEqual(pool.pool_size(), 0)

    def test_leased_processes_are_never_reaped(self):
        pool, factory, clock, _ = make_pool(idle_ttl_seconds=10.0)
        proc = pool.acquire_process()
        clock.advance(1000.0)
        self.assertEqual(pool.reap_idle(), 0)
        self.assertFalse(proc.closed)
        pool.release_process(proc)
        clock.advance(11.0)
        self.assertEqual(pool.reap_idle(), 1)
        pool.shutdown()

    def test_reaped_slot_allows_fresh_spawn(self):
        pool, factory, clock, _ = make_pool(max_size=1, idle_ttl_seconds=30.0)
        proc = pool.acquire_process()
        pool.release_process(proc)
        clock.advance(31.0)
        self.assertEqual(pool.reap_idle(), 1)
        fresh = pool.acquire_process(timeout=0.0)
        self.assertEqual(factory.launch_calls, 2)
        self.assertIsNot(fresh, proc)
        pool.shutdown()


class ShutdownTests(unittest.TestCase):
    """shutdown closes everything and is idempotent."""

    def test_shutdown_closes_all_processes_and_driver(self):
        pool, factory, clock, playwright = make_pool(max_size=2)
        p1 = pool.acquire_process()
        p2 = pool.acquire_process()
        pool.shutdown()
        self.assertTrue(p1.closed)
        self.assertTrue(p2.closed)
        self.assertEqual(playwright.stop_calls, 1)
        self.assertEqual(pool.pool_size(), 0)

    def test_shutdown_is_idempotent(self):
        pool, _, _, playwright = make_pool()
        pool.acquire_process()
        pool.shutdown()
        pool.shutdown()
        self.assertEqual(playwright.stop_calls, 1)

    def test_acquire_after_shutdown_raises(self):
        pool, _, _, _ = make_pool()
        pool.shutdown()
        with self.assertRaises(RuntimeError):
            pool.acquire_process(timeout=0.0)


if __name__ == "__main__":
    unittest.main()
