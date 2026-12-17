"""The browser health heartbeat: a single-driver tick on its own thread.

The pool's :meth:`~ralphman.browser.pool.BrowserPool.reap_idle` and the
session manager's :meth:`~ralphman.browser.session.SessionManager.
reap_expired` are plain ticks; something must drive them — and the
``browser`` subsystem's health heartbeat rides the same pass so the
aggregator's wedged detection sees one coherent publisher.

The driver used to be the scheduler's per-pass ``maintenance_hook``,
which starved the heartbeat for the entire duration of any goal loop
(the scheduler thread is blocked in the worker join while a card
runs). The browser pool is thread-free and on-demand, so this module
runs its own daemon ticker thread instead (precedent: the chat-store
flush timer, the board card poller):

* every ``tick_interval`` seconds of the injected clock it publishes
  the heartbeat (cheap reads only; a missing bus disables publishing
  entirely),
* every ``interval`` seconds it also runs one reaping pass
  (:func:`~ralphman.browser.runtime.run_browser_maintenance`), and
* the payload always carries ``scheduler_busy`` — and ``current_card_id``
  while busy — read from the scheduler's public liveness surface, so an
  operator can tell "pool unhealthy" from "scheduler busy" (mirrors the
  ``loop_worker_alive`` design in :mod:`ralphman.scheduler_health`).

Exactly one instance drives the browser subsystem at a time (server
wiring starts/stops it; tests join it on teardown).
"""

from __future__ import annotations

import logging
import threading
from typing import Optional, Protocol

try:  # package-qualified import (parent dir on sys.path)
    from shared.clock import Clock, RealClock
except ImportError:  # running with shared/ itself on sys.path
    from clock import Clock, RealClock

logger = logging.getLogger(__name__)

__all__ = [
    "BROWSER_SUBSYSTEM",
    "DEFAULT_HEARTBEAT_TICK_INTERVAL_SECONDS",
    "DEFAULT_MAINTENANCE_INTERVAL_SECONDS",
    "BrowserHeartbeatTicker",
]

#: The subsystem name the browser runtime publishes under on the
#: health bus (rendered generically by the health view).
BROWSER_SUBSYSTEM = "browser"

#: How often the heartbeat publish runs (seconds, virtual-time
#: friendly: measured on the injected clock, not wall time).
DEFAULT_HEARTBEAT_TICK_INTERVAL_SECONDS = 10.0

#: How often the reaper tick actually runs (seconds; must be a
#: multiple of the heartbeat tick — the heartbeat cadence bounds how
#: precisely the reaper cadence can be hit).
DEFAULT_MAINTENANCE_INTERVAL_SECONDS = 60.0

#: Slice length for each interruptible wait between clock reads.
_WAIT_SLICE_SECONDS = 0.05


class SchedulerLiveness(Protocol):
    """The read-only scheduler surface the heartbeat payload needs."""

    @property
    def loop_busy(self) -> bool:
        """True while a goal-loop card is in flight."""
        ...

    @property
    def current_card_id(self) -> Optional[str]:
        """The id of the card whose loop is running, if any."""
        ...


class BrowserHeartbeatTicker:
    """One daemon thread: publish health each tick, reap periodically.

    Parameters
    ----------
    clock:
        Shared clock (``shared/clock.py`` protocol) driving the wait
        and rate limiting; tests inject ``FakeClock``.
    tick_interval:
        Seconds between heartbeat publishes (and the wait granularity
        for virtual time).
    interval:
        Minimum seconds between two reaping passes.
    health_bus:
        The health bus to publish onto; ``None`` disables publishing.
    scheduler:
        The scheduler whose liveness surface (``loop_busy`` /
        ``current_card_id``) is surfaced in the payload; ``None``
        reports idle.
    """

    def __init__(
        self,
        *,
        clock: Optional[Clock] = None,
        tick_interval: float = DEFAULT_HEARTBEAT_TICK_INTERVAL_SECONDS,
        interval: float = DEFAULT_MAINTENANCE_INTERVAL_SECONDS,
        health_bus=None,
        scheduler: Optional[SchedulerLiveness] = None,
    ) -> None:
        self._clock = clock or RealClock()
        self._tick_interval = float(tick_interval)
        self._interval = float(interval)
        self._health_bus = health_bus
        self._scheduler = scheduler
        self._stop = threading.Event()
        self._last_tick_at: Optional[float] = None
        self._last_reap_at: Optional[float] = None
        self._last_result: dict = {}
        self._thread: Optional[threading.Thread] = None

    # -- lifecycle ----------------------------------------------------------

    def start(self) -> None:
        """Start the ticker thread. No-op when already running."""
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run, name="browser-heartbeat", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        """Signal the ticker thread to stop and join it (no orphans)."""
        self._stop.set()
        self._clock.wake()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout)
        self._thread = None

    # -- the tick ------------------------------------------------------------

    def tick(self) -> None:
        """One tick: maybe reap, always publish. The thread's body unit."""
        now = self._clock.now()
        # The first tick runs immediately (establishes both baselines);
        # after that each is rate-limited on the injected clock.
        do_reap = (
            self._last_tick_at is None
            or now - self._last_reap_at >= self._interval
        )
        self._last_tick_at = now
        if do_reap:
            self._last_reap_at = now
            try:
                from ralphman.browser import runtime
                self._last_result = runtime.run_browser_maintenance()
            except Exception:
                logger.warning("browser heartbeat reap pass failed",
                               exc_info=True)
                self._last_result = {}
        self._publish()

    def _run(self) -> None:
        """The ticker thread body: tick, wait, repeat until stopped.

        Crash policy mirrors the scheduler's per-pass guard: a raising
        tick is logged and the loop keeps going — a dead ticker would
        present as a wedged subsystem with no publisher to explain it.
        """
        try:
            while not self._stop.is_set():
                try:
                    self.tick()
                except Exception:
                    logger.warning("browser heartbeat tick failed",
                                   exc_info=True)
                self._wait()
        except BaseException:
            logger.critical("browser heartbeat thread died", exc_info=True)
            raise

    def _wait(self) -> None:
        """Sleep one slice so virtual time (FakeClock) or a stop wakes us."""
        try:
            self._clock.sleep(_WAIT_SLICE_SECONDS)
        except AttributeError:
            self._stop.wait(_WAIT_SLICE_SECONDS)
        self._stop.wait(_WAIT_SLICE_SECONDS)

    # -- inspection seams ------------------------------------------------------

    @property
    def last_result(self) -> dict:
        """The last reaping pass's counts (test/inspection seam)."""
        return dict(self._last_result)

    # -- internals ---------------------------------------------------------

    def _scheduler_context(self) -> tuple:
        """``(busy, current_card_id)`` from the scheduler's public surface.

        A missing scheduler reports idle; a raising surface reports
        idle too (best-effort: the heartbeat must never fail because
        the liveness read did).
        """
        scheduler = self._scheduler
        if scheduler is None:
            return False, None
        try:
            return bool(scheduler.loop_busy), scheduler.current_card_id
        except Exception:
            logger.debug("scheduler liveness read for browser heartbeat "
                         "failed", exc_info=True)
            return False, None

    def _publish(self) -> None:
        """Best-effort heartbeat publish; never affects the ticker loop."""
        if self._health_bus is None:
            return
        try:
            from ralphman.browser import runtime
            try:  # package-qualified import (server path)
                from ralphman.health.bus import HealthPublisher
            except ImportError:  # running with ralphman/ on sys.path
                from health.bus import HealthPublisher
            data = runtime.get_browser_health_data()
            if data is None:
                # Nothing built yet: the pool exists lazily, so report
                # a quiet healthy subsystem instead of staying silent
                # (a silent publisher is flagged wedged by the
                # aggregator; "not built" is not "wedged").
                data = {"built": False, "degraded": False}
            data.setdefault("degraded", False)
            busy, card_id = self._scheduler_context()
            data["scheduler_busy"] = busy
            # The card id accompanies the busy flag (present whenever a
            # loop is in flight) so the payload itself says what the
            # scheduler is working on.
            if busy or card_id is not None:
                data["current_card_id"] = card_id
            status = "degraded" if data["degraded"] else "healthy"
            HealthPublisher(self._health_bus, BROWSER_SUBSYSTEM).publish(
                status, **data)
        except Exception:
            logger.debug("browser health heartbeat publish failed",
                         exc_info=True)
