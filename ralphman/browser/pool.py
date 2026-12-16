"""Bounded pool of warm headless Chromium processes.

Design
------
The pool exists to keep browser launch costs (the expensive part of
every tool call) off the request path while bounding total memory use:

* **Bounded** -- ``max_size`` caps how many Chromium processes exist at
  once. This is the memory guard: an unbounded pool would let a burst
  of concurrent leases fork as many browsers as the box can handle.
* **Warm, lazy spawn** -- processes are launched on demand (the first
  ``acquire_process``), not pre-warmed at import, so an idle system
  pays nothing. The :class:`~playwright.sync_api.Playwright` driver
  instance is started once on first use and shared by every process;
  a process is a headless Chromium launched *through* that driver.
* **Leases get processes** -- an acquire hands out a warm process and
  counts it as an active lease. When every process is leased, acquire
  waits up to ``timeout`` seconds for one to be released and otherwise
  raises :class:`PoolExhausted`, the retryable error carrying the
  count of active leases. Acquire NEVER blocks unboundedly.
  Contexts (per-session isolation on a pooled process) are a later
  concern; this module manages processes only.
* **Idle reaping** -- a process that is not leased and has sat idle
  beyond ``idle_ttl_seconds`` is closed and removed from the pool, so
  idle memory shrinks back to zero. The reaper is a plain
  :meth:`BrowserPool.reap_idle` tick driven by whatever loop the
  caller runs (and by tests with the shared clock seam from
  ``docs/clock-seam.md``); the pool never spawns its own thread.

Testability
-----------
Every external boundary is injectable:

* ``process_factory`` -- builds one warm process (Playwright driver +
  Chromium launch) in production, a fake in tests;
* ``clock`` -- the shared clock protocol (``shared/clock.py``); tests
  inject ``FakeClock`` and drive reaping deterministically;
* ``acquire`` waits through ``threading.Condition`` (interruptible,
  with a bound), not wall-clock polling.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable, Optional

logger = logging.getLogger(__name__)

from shared.clock import Clock, RealClock

__all__ = [
    "BrowserPool",
    "PoolExhausted",
    "DEFAULT_MAX_SIZE",
    "DEFAULT_IDLE_TTL_SECONDS",
    "DEFAULT_ACQUIRE_TIMEOUT_SECONDS",
]

#: Default pool cap: the memory guard. Small on purpose -- every entry
#: is a full Chromium process.
DEFAULT_MAX_SIZE = 3

#: How long an idle (unleased) process may sit warm before the reaper
#: closes it.
DEFAULT_IDLE_TTL_SECONDS = 120.0

#: Default bound on how long ``acquire_process`` waits for a free
#: process before declaring exhaustion. Never unbounded.
DEFAULT_ACQUIRE_TIMEOUT_SECONDS = 12.0

#: Upper bound on a single ``Waiter.wait`` round, in the wait
#: primitive's own time base. The deadline loop re-checks the bound
#: after each round, so a missed or empty wake can only cost one slice.
_WAIT_SLICE_SECONDS = 0.25

#: Process-factory protocol: ``factory(playwright)`` returns a warm
#: process handle. Production launches headless Chromium through the
#: shared Playwright driver; tests inject a fake.
ProcessFactory = Callable[[Any], Any]


class Waiter:
    """Bounded blocking wait for the pool's acquire/release handshake.

    Wraps a private condition over the pool's own lock: wait rounds
    park WITHOUT holding the lock, so notifiers (release, shutdown,
    clock advance) never block behind a parked waiter. Each round
    waits at most ``_WAIT_SLICE_SECONDS`` in real time, so the
    caller's deadline loop stays authoritative: a wake, a missed
    wake, or an empty wake all end within one slice, and the
    deadline is re-checked afterwards. Tests inject a ``wake``
    callable (typically ``FakeClock.wake``) so ``advance()`` releases
    parked rounds deterministically; the default has no external
    wake source and relies on the slice bound alone.
    """

    def __init__(
        self,
        wake: Optional[Callable[[], None]] = None,
        lock: Optional[threading.Lock] = None,
    ) -> None:
        self._wake = wake
        self._cond = threading.Condition(lock)

    def wait(self, seconds: float) -> None:
        if seconds <= 0:
            return
        slice_seconds = min(float(seconds), _WAIT_SLICE_SECONDS)
        with self._cond:
            self._cond.wait(slice_seconds)
        if self._wake is not None:
            self._wake()

    def notify_waiters(self) -> None:
        """Wake every parked wait round. Idempotent; safe from any thread."""
        with self._cond:
            self._cond.notify_all()





def _default_process_factory(playwright: Any) -> Any:
    """Launch one warm headless Chromium process through ``playwright``.

    The browser handle is the process: Playwright processes exist per
    launched browser, so keeping the browser object alive keeps the
    OS-level Chromium process warm and ready for a context to attach.
    """
    return playwright.chromium.launch(headless=True)


def _default_playwright_factory() -> Any:
    """Start the shared Playwright driver instance (once per pool)."""
    from playwright.sync_api import sync_playwright

    return sync_playwright().start()


class PoolExhausted(Exception):
    """Retryable: every pool slot is leased and none freed in time.

    ``active_leases`` is the count of currently leased processes at
    the moment the wait timed out, so callers can report exactly what
    the pool was doing when it refused the acquire.
    """

    def __init__(self, active_leases: int) -> None:
        self.active_leases = active_leases
        super().__init__(
            "pool exhausted, %d leases active, retry shortly" % active_leases
        )


class _Slot:
    """Bookkeeping for one pooled process."""

    __slots__ = ("proc", "leased", "idle_since")

    def __init__(self, proc: Any, idle_since: float) -> None:
        self.proc = proc
        self.leased = False
        self.idle_since = idle_since


class BrowserPool:
    """A bounded pool of warm headless Chromium processes.

    Parameters
    ----------
    max_size:
        Hard cap on the number of processes the pool may hold.
    idle_ttl_seconds:
        Unleased age beyond which :meth:`reap_idle` closes a process.
    process_factory:
        ``factory(playwright) -> process``; injectable test seam.
    playwright_factory:
        Zero-arg callable starting the shared Playwright driver;
        injectable test seam.
    clock:
        Shared clock (``shared/clock.py`` protocol) used for the
        reaper TTL and for acquire waits. Defaults to :class:`RealClock`.
    """

    def __init__(
        self,
        max_size: int = DEFAULT_MAX_SIZE,
        *,
        idle_ttl_seconds: float = DEFAULT_IDLE_TTL_SECONDS,
        process_factory: Optional[ProcessFactory] = None,
        playwright_factory: Optional[Callable[[], Any]] = None,
        clock: Optional[Clock] = None,
        waiter: Optional[Waiter] = None,
    ) -> None:
        if max_size < 1:
            raise ValueError("max_size must be at least 1")
        self.max_size = max_size
        self.idle_ttl_seconds = idle_ttl_seconds
        self._process_factory = process_factory or _default_process_factory
        self._playwright_factory = playwright_factory or _default_playwright_factory
        self._clock = clock or RealClock()
        self._state_lock = threading.Lock()
        self._lock = threading.Condition(self._state_lock)
        #: Test seam: the blocking primitive acquire waits on. The
        #: default waiter shares the pool's lock (a separate
        #: condition object over it), so releases and shutdown wake
        #: parked wait rounds directly without the lock ever being
        #: held while parked; waits are sliced in real time so the
        #: deadline loop stays authoritative even if a wake is missed.
        self._waiter = waiter or Waiter(lock=self._state_lock)
        self._slots: list[_Slot] = []
        self._active_leases = 0
        self._playwright: Any = None
        self._closed = False

    # -- introspection ---------------------------------------------------

    @property
    def active_leases(self) -> int:
        """How many processes are currently leased out."""
        with self._lock:
            return self._active_leases

    def pool_size(self) -> int:
        """How many processes the pool currently holds (warm or leased)."""
        with self._lock:
            return len(self._slots)

    # -- acquire / release -------------------------------------------------

    def acquire_process(self, timeout: float = DEFAULT_ACQUIRE_TIMEOUT_SECONDS) -> Any:
        """Acquire a warm process, spawning one if the pool can grow.

        Returns an available process (spawning a fresh warm one when
        the pool has room and nothing is idle). If every process is
        leased, waits up to ``timeout`` seconds for a release; raises
        :class:`PoolExhausted` (retryable, carrying the active-lease
        count) when the wait expires or the pool is already at its cap
        with everything leased. Never blocks unboundedly.
        """
        with self._lock:
            if self._closed:
                raise RuntimeError("pool is shut down")
            deadline = self._clock.monotonic() + max(timeout, 0.0)
            while True:
                free = self._take_free_slot_locked()
                if free is not None:
                    return free
                if len(self._slots) < self.max_size:
                    return self._spawn_locked()
                # At cap with everything leased: wait for a release,
                # bounded by `timeout` on the clock the pool was given.
                # The wait must never hang even if wakeups are missed,
                # so the bound is absolute; the waiter's slice rounds
                # keep it responsive to wakes (release, shutdown, or
                # clock advance) and to their absence alike.
                remaining = deadline - self._clock.monotonic()
                if remaining <= 0:
                    raise PoolExhausted(self._active_leases)
                self._lock.release()
                try:
                    self._waiter.wait(remaining)
                finally:
                    self._lock.acquire()
                if self._closed:
                    raise RuntimeError("pool is shut down")

    def release_process(self, proc: Any) -> None:
        """Return a leased process to the pool as available for reuse.

        Releasing an unknown or already-available process is a
        no-op: callers may release defensively. A successful release
        also wakes parked wait rounds.
        """
        with self._lock:
            released = False
            for slot in self._slots:
                if slot.proc is proc and slot.leased:
                    slot.leased = False
                    slot.idle_since = self._clock.now()
                    self._active_leases -= 1
                    released = True
                    break
        if released:
            self._wake_waiters()

    def _wake_waiters(self) -> None:
        """Wake every parked wait round."""
        self._waiter.notify_waiters()

    # -- idle reaping ------------------------------------------------------

    def reap_idle(self) -> int:
        """Close processes idle longer than ``idle_ttl_seconds``.

        Called by whatever periodic loop the host runs (and directly by
        tests with a fake clock). Returns how many processes were
        closed. Idle time is measured from when a process became
        available (spawn time for a never-leased process, release time
        otherwise) via the injected clock, so reaping is deterministic
        under :class:`~shared.testing.FakeClock`.
        """
        now = self._clock.now()
        reaped: list[_Slot] = []
        with self._lock:
            if self._closed:
                return 0
            survivors = []
            for slot in self._slots:
                if not slot.leased and now - slot.idle_since >= self.idle_ttl_seconds:
                    reaped.append(slot)
                else:
                    survivors.append(slot)
            self._slots = survivors
        for slot in reaped:
            self._close_proc(slot.proc)
        return len(reaped)

    # -- shutdown ------------------------------------------------------------

    def shutdown(self) -> None:
        """Close every process and stop the Playwright driver.

        Idempotent: calling it twice (or after processes were already
        reaped) is safe. Waiters blocked in ``acquire_process`` are
        woken and fail with :class:`RuntimeError` rather than hanging.
        """
        with self._lock:
            slots, self._slots = self._slots, []
            self._closed = True
            self._lock.notify_all()
        self._waiter.notify_waiters()
        for slot in slots:
            self._close_proc(slot.proc)
        playwright, self._playwright = self._playwright, None
        if playwright is not None:
            try:
                playwright.stop()
            except Exception:  # best-effort: shutdown must stay idempotent
                logger.debug("playwright driver stop failed", exc_info=True)

    # -- internals (call under self._lock unless noted) ----------------------

    def _take_free_slot_locked(self) -> Any:
        """Claim and return an unleased process, or ``None``."""
        for slot in self._slots:
            if not slot.leased:
                slot.leased = True
                self._active_leases += 1
                return slot.proc
        return None

    def _spawn_locked(self) -> Any:
        """Start the shared driver if needed and add a warm process."""
        if self._playwright is None:
            self._playwright = self._playwright_factory()
        try:
            proc = self._process_factory(self._playwright)
        except Exception:
            logger.warning(
                "failed to launch pooled browser process", exc_info=True
            )
            raise
        slot = _Slot(proc, self._clock.now())
        slot.leased = True
        self._slots.append(slot)
        self._active_leases += 1
        return proc

    def _close_proc(self, proc: Any) -> None:
        """Close one process handle; failures are logged, not raised."""
        try:
            proc.close()
        except Exception:
            logger.debug("closing pooled browser process failed", exc_info=True)
