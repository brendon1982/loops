"""Unit tests for :mod:`ralphman.browser.session` with fake boundaries.

Every external boundary is a fake: the pool (fake ``acquire_process`` /
``release_process``), the browser context (fake contexts with their own
cookie/storage jars), and time (the shared clock seam — ``FakeClock``).
No Playwright, no browser, no network, no filesystem here; the
real-browser path is covered by ``tests/browser/test_browser_session_integration.py``.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from ralphman.browser.pool import PoolExhausted  # noqa: E402
from ralphman.browser.session import (  # noqa: E402
    LeaseExpiredError,
    LeaseOwnershipError,
    SessionManager,
)
from ralphman.browser.types import LEASE_EXPIRED_ERROR  # noqa: E402
from ralphman.shared.testing import FakeClock  # noqa: E402


class FakeContext:
    """Stand-in for a Playwright browser context.

    Carries its own cookie/storage store so tests can prove contexts
    are isolation boundaries: state set in one is invisible to another.
    """

    def __init__(self, index: int) -> None:
        self.index = index
        self.cookies: dict = {}
        self.storage: dict = {}
        self.closed = False

    def set_cookie(self, name: str, value: str) -> None:
        if self.closed:
            raise RuntimeError("context is closed")
        self.cookies[name] = value

    def get_cookie(self, name: str):
        if self.closed:
            raise RuntimeError("context is closed")
        return self.cookies.get(name)

    def close(self) -> None:
        self.closed = True


class FakeProcess:
    """Stand-in for a warm Chromium process handle."""

    def __init__(self, index: int) -> None:
        self.index = index
        self.closed = False
        #: Contexts created on this process (all fresh per new_context).
        self.contexts: list = []

    def new_context(self) -> FakeContext:
        if self.closed:
            raise RuntimeError("process is closed")
        context = FakeContext(len(self.contexts) + 1)
        self.contexts.append(context)
        return context

    def close(self) -> None:
        self.closed = True


class FakePool:
    """Stand-in for :class:`~ralphman.browser.pool.BrowserPool`.

    Mirrors the pool API the session manager uses: a bounded set of
    processes handed out through ``acquire_process`` (raising
    ``PoolExhausted`` when all are leased and ``timeout`` is 0) and
    returned through ``release_process``.
    """

    def __init__(self, size: int = 3) -> None:
        self.max_size = size
        self.processes = [FakeProcess(i + 1) for i in range(size)]
        self.leased: list = []
        #: Every process handed out by acquire, in order.
        self.handed_out: list = []

    def acquire_process(self, timeout: float = 12.0) -> FakeProcess:
        for proc in self.processes:
            if proc not in self.leased:
                self.leased.append(proc)
                if proc not in self.handed_out:
                    self.handed_out.append(proc)
                return proc
        raise PoolExhausted(len(self.leased))

    def release_process(self, proc) -> None:
        if proc in self.leased:
            self.leased.remove(proc)

    def active_leases(self) -> int:
        return len(self.leased)


def make_manager(clock=None, **kwargs) -> tuple:
    """Build a SessionManager wired entirely to fakes."""
    clock = clock if clock is not None else FakeClock(start=1000.0)
    pool = FakePool(kwargs.pop("size", 3))
    manager = SessionManager(
        pool,
        clock=clock,
        lease_id_factory=_counter_id_factory(),
        **kwargs,
    )
    return manager, pool, clock


def _counter_id_factory():
    counter = {"n": 0}

    def factory() -> str:
        counter["n"] += 1
        return "lease-%d" % counter["n"]

    return factory


class AcquireTests(unittest.TestCase):
    def test_acquire_binds_lease_to_chat_with_fresh_context(self):
        manager, pool, clock = make_manager(ttl_seconds=100.0)
        lease = manager.acquire("chat-a")
        self.assertEqual(lease.chat_id, "chat-a")
        self.assertEqual(lease.lease_id, "lease-1")
        self.assertEqual(lease.expires_at, clock.now() + 100.0)
        self.assertIsNotNone(lease.context)
        # The context is a FRESH one created on the pooled process.
        self.assertIs(lease.context, pool.handed_out[0].contexts[0])
        self.assertEqual(len(pool.handed_out[0].contexts), 1)

    def test_each_lease_gets_a_fresh_context_even_on_shared_process(self):
        # A single-slot pool forces both chats onto the same process;
        # contexts must still be distinct objects (isolation boundary).
        manager, pool, _clock = make_manager(size=1)
        # Hold the single process with chat-a, release for chat-b.
        lease_a = manager.acquire("chat-a")
        proc_a = lease_a.extra["process"]
        ctx_a = lease_a.context
        manager.release("chat-a")
        # (pool is empty again: the release freed the warm process)
        lease_b = manager.acquire("chat-b")
        # Same process reused, but a DIFFERENT fresh context each lease.
        self.assertIs(proc_a, lease_b.extra["process"])
        self.assertIs(proc_a, pool.handed_out[0])
        self.assertIsNot(ctx_a, lease_b.context)
        self.assertEqual(len(pool.processes[0].contexts), 2)

    def test_context_isolation_between_chats(self):
        manager, pool, _clock = make_manager(size=2)
        lease_a = manager.acquire("chat-a")
        ctx_a = lease_a.context
        # Both chats hold a live lease concurrently; each got its own
        # fresh context (on separate pooled processes).
        lease_b = manager.acquire("chat-b")
        ctx_a.set_cookie("session", "secret-a")
        self.assertEqual(ctx_a.get_cookie("session"), "secret-a")
        self.assertIsNone(lease_b.context.get_cookie("session"))
        lease_b.context.set_cookie("session", "secret-b")
        self.assertEqual(ctx_a.get_cookie("session"), "secret-a")
        self.assertEqual(lease_b.context.get_cookie("session"), "secret-b")
        self.assertIsNot(ctx_a, lease_b.context)
        manager.release("chat-a")
        manager.release("chat-b")

    def test_acquire_reuses_live_lease_and_refreshes_ttl(self):
        manager, pool, clock = make_manager(ttl_seconds=100.0)
        first = manager.acquire("chat-a")
        clock.advance(40.0)
        second = manager.acquire("chat-a")
        self.assertIs(first, second)
        self.assertEqual(second.expires_at, clock.now() + 100.0)
        # No second process/context was created for the reuse.
        self.assertEqual(len(pool.handed_out), 1)

    def test_acquire_replaces_lapsed_lease_for_same_chat(self):
        manager, pool, clock = make_manager(ttl_seconds=50.0)
        first = manager.acquire("chat-a")
        first_context = first.context
        clock.advance(50.0)
        second = manager.acquire("chat-a")
        self.assertIsNot(first, second)
        self.assertTrue(first_context.closed)
        # The same warm process was recycled: released on discard, then
        # re-acquired for the replacement lease (never respawned).
        self.assertIn(pool.handed_out[0], pool.leased)
        self.assertEqual(len(pool.handed_out), 1)
        self.assertEqual(pool.active_leases(), 1)

    def test_pool_exhaustion_propagates(self):
        manager, pool, _clock = make_manager(size=2)
        manager.acquire("chat-a")
        manager.acquire("chat-b")
        with self.assertRaises(PoolExhausted) as ctx:
            manager.acquire("chat-c")
        self.assertEqual(ctx.exception.active_leases, 2)

    def test_invalid_chat_id_rejected(self):
        manager, pool, _clock = make_manager()
        for bad in ("", None, 42):
            with self.assertRaises(ValueError):
                manager.acquire(bad)


class TtlTests(unittest.TestCase):
    def test_touch_refreshes_expiry_and_reports_remaining(self):
        manager, pool, clock = make_manager(ttl_seconds=100.0)
        manager.acquire("chat-a")
        clock.advance(60.0)
        remaining = manager.touch("chat-a")
        self.assertEqual(remaining, 100.0)
        self.assertEqual(manager.ttl_remaining("chat-a"), 100.0)

    def test_ttl_remaining_without_lease_is_none(self):
        manager, pool, _clock = make_manager()
        self.assertIsNone(manager.ttl_remaining("chat-a"))

    def test_expired_lease_reports_zero_remaining(self):
        manager, pool, clock = make_manager(ttl_seconds=30.0)
        lease = manager.acquire("chat-a")
        clock.advance(30.0)
        self.assertEqual(manager.ttl_remaining("chat-a"), 0.0)
        self.assertGreaterEqual(lease.expires_at, clock.now())


class ExpiryTests(unittest.TestCase):
    def test_get_on_expired_lease_raises_prescribed_error(self):
        manager, pool, clock = make_manager(ttl_seconds=30.0)
        lease = manager.acquire("chat-a")
        clock.advance(30.0)
        with self.assertRaises(LeaseExpiredError) as ctx:
            manager.get("chat-a")
        self.assertEqual(ctx.exception.lease_id, lease.lease_id)
        self.assertEqual(
            ctx.exception.result.error,
            "%s (lease %s)" % (LEASE_EXPIRED_ERROR, lease.lease_id))
        self.assertFalse(ctx.exception.result.retryable)

    def test_touch_on_expired_lease_raises_prescribed_error(self):
        manager, pool, clock = make_manager(ttl_seconds=30.0)
        manager.acquire("chat-a")
        clock.advance(31.0)
        with self.assertRaises(LeaseExpiredError):
            manager.touch("chat-a")

    def test_require_on_expired_lease_raises_prescribed_error(self):
        manager, pool, clock = make_manager(ttl_seconds=30.0)
        lease = manager.acquire("chat-a")
        clock.advance(30.0)
        with self.assertRaises(LeaseExpiredError) as ctx:
            manager.require(lease.lease_id, "chat-a")
        self.assertIn(LEASE_EXPIRED_ERROR, ctx.exception.result.error)

    def test_reaper_closes_expired_context_and_frees_process(self):
        manager, pool, clock = make_manager(ttl_seconds=30.0)
        lease = manager.acquire("chat-a")
        context = lease.context
        proc = pool.handed_out[0]
        clock.advance(30.0)
        reaped = manager.reap_expired()
        self.assertEqual(reaped, 1)
        self.assertTrue(context.closed)
        self.assertNotIn(proc, pool.leased)
        self.assertEqual(manager.active_chats(), [])

    def test_reaper_spares_live_leases(self):
        manager, pool, clock = make_manager(ttl_seconds=100.0)
        lease = manager.acquire("chat-a")
        clock.advance(99.0)
        self.assertEqual(manager.reap_expired(), 0)
        self.assertFalse(lease.context.closed)

    def test_reap_expired_then_acquire_works(self):
        manager, pool, clock = make_manager(ttl_seconds=30.0, size=1)
        manager.acquire("chat-a")
        clock.advance(30.0)
        manager.reap_expired()
        lease = manager.acquire("chat-a")  # must not hang or error
        self.assertFalse(lease.context.closed)
        self.assertEqual(pool.active_leases(), 1)


class OwnershipTests(unittest.TestCase):
    def test_get_returns_only_own_chat_lease(self):
        manager, pool, _clock = make_manager()
        lease_a = manager.acquire("chat-a")
        lease_b = manager.acquire("chat-b")
        self.assertIs(manager.get("chat-a"), lease_a)
        self.assertIs(manager.get("chat-b"), lease_b)

    def test_get_never_sees_another_chats_lease(self):
        manager, pool, _clock = make_manager()
        manager.acquire("chat-a")
        self.assertIsNone(manager.get("chat-b"))

    def test_require_on_other_chats_lease_raises_ownership_error(self):
        manager, pool, _clock = make_manager()
        lease_a = manager.acquire("chat-a")  # used by the require() call below
        with self.assertRaises(LeaseOwnershipError) as ctx:
            manager.require(lease_a.lease_id, "chat-b")
        self.assertEqual(ctx.exception.owner_chat_id, "chat-a")

    def test_release_by_non_owner_is_rejected(self):
        manager, pool, _clock = make_manager()
        lease_a = manager.acquire("chat-a")
        # Release is keyed by chat: chat-b releasing "its own" (nonexistent)
        # lease is a no-op success, and chat-a's lease survives untouched.
        self.assertFalse(manager.release("chat-b"))
        self.assertIs(manager.get("chat-a"), lease_a)
        self.assertFalse(lease_a.context.closed)

    def test_touch_on_other_chat_does_not_refresh_it(self):
        manager, pool, clock = make_manager(ttl_seconds=100.0)
        manager.acquire("chat-a")
        clock.advance(20.0)
        # chat-b touching its OWN lease must not extend chat-a's window.
        manager.acquire("chat-b")
        manager.touch("chat-b")
        self.assertEqual(manager.ttl_remaining("chat-a"), 80.0)
        self.assertEqual(manager.ttl_remaining("chat-b"), 100.0)


class ReleaseTests(unittest.TestCase):
    def test_release_closes_context_and_returns_process(self):
        manager, pool, _clock = make_manager()
        lease = manager.acquire("chat-a")
        context = lease.context
        proc = pool.handed_out[0]
        self.assertTrue(manager.release("chat-a"))
        self.assertTrue(context.closed)
        self.assertNotIn(proc, pool.leased)
        self.assertEqual(pool.active_leases(), 0)
        self.assertIsNone(manager.get("chat-a"))

    def test_release_is_idempotent_no_op_success(self):
        manager, pool, _clock = make_manager()
        manager.acquire("chat-a")
        self.assertTrue(manager.release("chat-a"))
        # Second release: no lease, still a no-op success (False = nothing
        # to release, not an error).
        self.assertFalse(manager.release("chat-a"))
        self.assertFalse(manager.release("chat-never-existed"))

    def test_released_process_is_reused_not_respawned(self):
        manager, pool, _clock = make_manager(size=1)
        manager.acquire("chat-a")
        manager.release("chat-a")
        lease = manager.acquire("chat-b")
        self.assertIs(lease.extra["process"], pool.handed_out[0])
        self.assertEqual(len(pool.processes), 1)

    def test_release_after_expiry_still_frees_process(self):
        manager, pool, clock = make_manager(ttl_seconds=30.0)
        lease = manager.acquire("chat-a")
        proc = pool.handed_out[0]
        context = lease.context
        clock.advance(30.0)
        # The lease lapsed but was not reaped; release must clean up.
        self.assertTrue(manager.release("chat-a"))
        self.assertTrue(context.closed)
        self.assertNotIn(proc, pool.leased)


class ValidationTests(unittest.TestCase):
    def test_non_positive_ttl_rejected(self):
        with self.assertRaises(ValueError):
            SessionManager(FakePool(), ttl_seconds=0)

    def test_context_close_failure_does_not_break_release(self):
        manager, pool, _clock = make_manager()
        lease = manager.acquire("chat-a")
        proc = pool.handed_out[0]

        def boom():
            raise RuntimeError("context close exploded")

        lease.context.close = boom
        self.assertTrue(manager.release("chat-a"))
        self.assertNotIn(proc, pool.leased)  # process freed regardless


if __name__ == "__main__":
    unittest.main()
