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
* **Idle reaping** -- an unleased process idle beyond
  ``idle_ttl_seconds`` is closed and removed, so idle memory shrinks
  back to zero. The reaper is a plain :meth:`BrowserPool.reap_idle`
  tick driven by whatever loop the caller runs (and by tests with the
  shared clock seam from ``docs/clock-seam.md``); the pool never
  spawns its own thread.
* **Healing** -- every acquire health-checks the shared driver (via an
  injectable probe) and discards unleased slots whose process died. A
  spawn that hits a dead driver connection rebuilds the driver and
  retries once, so a poisoned pool heals on the next acquire instead
  of serving the dead state forever.

Testability
-----------
Every external boundary is injectable via constructor parameters:
process launch, driver start, the shared clock seam, the blocking
wait primitive, and the driver-liveness probe.
"""

from __future__ import annotations

import logging
import threading
from typing import Any, Optional
from collections.abc import Callable

logger = logging.getLogger(__name__)

from ralphman.shared.clock import Clock, RealClock

from ralphman.browser.connhealth import (
    HealthProbe,
    default_health_probe,
    is_connection_dead_error,
    process_alive,
)
from ralphman.browser.heallog import driver_pid, format_heal_context
from ralphman.browser.poolwait import Waiter

# ``Waiter`` is re-exported here: the blocking primitive moved to
# ``poolwait.py`` but lives conceptually in the pool module.
__all__ = [
    "DEFAULT_ACQUIRE_TIMEOUT_SECONDS",
    "DEFAULT_IDLE_TTL_SECONDS",
    "DEFAULT_MAX_SIZE",
    "BrowserPool",
    "PoolExhausted",
    "Waiter",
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

#: Process-factory protocol: ``factory(playwright)`` returns a warm
#: process handle. Production launches headless Chromium through the
#: shared Playwright driver; tests inject a fake.
ProcessFactory = Callable[[Any], Any]



def _default_process_factory(playwright: Any) -> Any:
    """Launch one warm headless Chromium process through ``playwright``.

    The browser handle IS the process: keeping it alive keeps the
    OS-level Chromium process warm for a context to attach.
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

    __slots__ = ("idle_since", "leased", "proc")

    def __init__(self, proc: Any, idle_since: float) -> None:
        self.proc = proc
        self.leased = False
        self.idle_since = idle_since


class BrowserPool:
    """A bounded pool of warm headless Chromium processes.

    ``max_size`` is the hard cap on pooled processes; every other
    parameter is an injectable test seam (process/playwright factories,
    the shared clock from ``shared/clock.py``, the waiter, and the
    driver-health probe), all documented inline.
    """

    def __init__(
        self,
        max_size: int = DEFAULT_MAX_SIZE,
        *,
        idle_ttl_seconds: float = DEFAULT_IDLE_TTL_SECONDS,
        process_factory: ProcessFactory | None = None,
        playwright_factory: Callable[[], Any] | None = None,
        health_probe: HealthProbe | None = None,
        clock: Clock | None = None,
        waiter: Waiter | None = None,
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
        #: default waiter shares the pool's lock; waits are sliced in
        #: real time so a missed wake costs at most one slice.
        self._waiter = waiter or Waiter(lock=self._state_lock)
        self._health_probe = health_probe or default_health_probe
        self._slots: list[_Slot] = []
        self._active_leases = 0
        self._playwright: Any = None
        #: Monotonic timestamp of the driver's last successful
        #: round-trip (last driver (re)start). Pure observability:
        #: feeds the heal log's idle-since field. None until first use.
        self._driver_last_roundtrip: float | None = None
        self._closed = False
        # Heal/reap counters surfaced on the health payload.
        self._heal_count = 0
        self._reap_count = 0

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

    @property
    def heal_count(self) -> int:
        """How many times a dead Playwright driver was rebuilt."""
        with self._lock:
            return self._heal_count

    @property
    def reap_count(self) -> int:
        """How many dead slots were discarded or TTL-reaped."""
        with self._lock:
            return self._reap_count

    def health_payload(self) -> dict:
        """Cheap, side-effect-free snapshot for the health bus.

        ``degraded`` flips true while the shared driver is known-dead
        (the next acquire heals it).
        """
        with self._lock:
            driver_alive = (
                self._playwright is None
                or self._health_probe(self._playwright)
            )
            return {
                "pool_size": len(self._slots),
                "max_size": self.max_size,
                "active_leases": self._active_leases,
                "idle_ttl_seconds": self.idle_ttl_seconds,
                "driver_alive": driver_alive,
                "heal_count": self._heal_count,
                "reap_count": self._reap_count,
                "degraded": not driver_alive,
            }

    # -- acquire / release -------------------------------------------------

    def acquire_process(self, timeout: float = DEFAULT_ACQUIRE_TIMEOUT_SECONDS) -> Any:
        """Acquire a warm process, spawning one if the pool can grow.

        Waits up to ``timeout`` seconds for a release when everything
        is leased; raises :class:`PoolExhausted` when the wait expires.
        """
        with self._lock:
            if self._closed:
                raise RuntimeError("pool is shut down")
            deadline = self._clock.monotonic() + max(timeout, 0.0)
            while True:
                # Heal a dead driver and drop free slots whose process
                # died; discarded slots free cap room for the spawn.
                self._ensure_driver_locked()
                self._discard_dead_free_slots_locked()
                free = self._take_free_slot_locked()
                if free is not None:
                    return free
                if len(self._slots) < self.max_size:
                    return self._spawn_locked()
                # At cap with everything leased: wait for a release,
                # bounded by `timeout` so the wait never hangs.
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

        Releasing an unknown or already-available process is a no-op.
        A successful release wakes parked wait rounds.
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
        self._waiter.notify_waiters()

    def discard_process(self, proc: Any) -> None:
        """Permanently remove a leased process (it died under its lease).

        Unlike :meth:`release_process`, the slot is dropped and never
        handed out again; freeing it wakes parked waiters.
        """
        with self._lock:
            slot = None
            for candidate in self._slots:
                if candidate.proc is proc:
                    slot = candidate
                    break
            if slot is None:
                return
            self._slots = [
                s for s in self._slots if s is not slot
            ]
            if slot.leased:
                self._active_leases -= 1
            self._reap_count += 1
            self._lock.notify_all()
        self._close_proc(proc)
        self._wake_waiters()

    # -- idle reaping ------------------------------------------------------

    def reap_idle(self) -> int:
        """Close processes idle longer than ``idle_ttl_seconds``.

        Called by whatever periodic loop the host runs; returns how
        many processes were closed. Idle time comes from the injected
        clock, so reaping is deterministic under ``FakeClock``.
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

        Idempotent. Waiters blocked in ``acquire_process`` are woken
        and fail with :class:`RuntimeError` rather than hanging.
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

    def _ensure_driver_locked(self) -> None:
        """Rebuild the shared driver when the health probe says it died.

        No-op while no driver exists yet (lazy build) or while it is
        connected. A dead driver is stopped best-effort and cleared.
        """
        if self._playwright is None:
            return
        if self._health_probe(self._playwright):
            return
        self._clear_driver_locked()
        self._heal_count += 1
        logger.warning(
            "browser pool: playwright driver died; rebuilt on next acquire"
        )

    def _discard_dead_free_slots_locked(self) -> None:
        """Close and drop unleased slots whose process is no longer alive.

        A process without a liveness hook is assumed alive; the hook is
        advisory. Leased slots are never touched here — a dying under a
        lease surfaces as a tool-level connection error and is healed
        on the next acquire.
        """
        dead = [
            slot for slot in self._slots
            if not slot.leased and not process_alive(slot.proc)
        ]
        if not dead:
            return
        self._slots = [
            slot for slot in self._slots
            if slot.leased or process_alive(slot.proc)
        ]
        self._reap_count += len(dead)
        for slot in dead:
            self._close_proc(slot.proc)

    def _take_free_slot_locked(self) -> Any:
        """Claim and return an unleased process, or ``None``."""
        for slot in self._slots:
            if not slot.leased:
                slot.leased = True
                self._active_leases += 1
                return slot.proc
        return None

    def _spawn_locked(self) -> Any:
        """Start the shared driver if needed and add a warm process.

        A spawn that hits a dead driver connection (the probe cannot
        see every death, e.g. a driver killed from outside) rebuilds
        the driver and retries ONCE, so a poisoned pool heals instead
        of failing every later acquire.
        """
        if self._playwright is None:
            self._build_driver_locked()
        try:
            proc = self._process_factory(self._playwright)
        except Exception as exc:
            if not is_connection_dead_error(exc):
                logger.warning(
                    "failed to launch pooled browser process", exc_info=True
                )
                raise
            # Diagnostics BEFORE the driver is stopped: pid liveness
            # and idle-since answer -- was the driver process killed,
            # or did the connection die inside a live process?
            detail = self._describe_heal_context_locked()
            self._clear_driver_locked()
            self._heal_count += 1
            logger.warning(
                "browser pool: driver connection dead during spawn; "
                "rebuilt and retrying once (%s)", detail, exc_info=True,
            )
            self._build_driver_locked()
            try:
                proc = self._process_factory(self._playwright)
            except Exception:
                logger.warning(
                    "failed to relaunch pooled browser process after "
                    "driver heal", exc_info=True,
                )
                raise
        slot = _Slot(proc, self._clock.now())
        slot.leased = True
        self._slots.append(slot)
        self._active_leases += 1
        return proc

    def _build_driver_locked(self) -> None:
        """Start the shared driver via the injected factory.

        Records the roundtrip clock and logs the driver's pid at debug
        (or says "not observable" -- Playwright exposes neither the
        Node subprocess pid nor its exit code).
        """
        self._playwright = self._playwright_factory()
        self._driver_last_roundtrip = self._clock.monotonic()
        pid = driver_pid(self._playwright)
        logger.debug(
            "browser pool: driver started; driver process pid %s",
            pid if pid is not None else "not observable on this driver type",
        )

    def _describe_heal_context_locked(self) -> str:
        """One-line heal diagnostics; formatting lives in ``heallog``.

        Called while the dying driver is still assigned (the pid
        liveness check needs it). Only free slots' contexts are
        counted; leased slots' contexts belong to the session layer.
        """
        contexts = sum(
            len(getattr(slot.proc, "contexts", ()) or ())
            for slot in self._slots
            if not slot.leased
        )
        return format_heal_context(
            self._playwright,
            last_roundtrip=self._driver_last_roundtrip,
            now=self._clock.monotonic(),
            active_leases=self._active_leases,
            free_slot_contexts=contexts,
        )

    def _clear_driver_locked(self) -> None:
        """Drop and best-effort-stop the current driver, if any."""
        playwright, self._playwright = self._playwright, None
        if playwright is None:
            return
        try:
            playwright.stop()
        except Exception:  # best-effort: the driver is already dead
            logger.debug("stopping dead playwright driver failed", exc_info=True)

    def _close_proc(self, proc: Any) -> None:
        """Close one process handle; failures are logged, not raised."""
        try:
            proc.close()
        except Exception:
            logger.debug("closing pooled browser process failed", exc_info=True)
