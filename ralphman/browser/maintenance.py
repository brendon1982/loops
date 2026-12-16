"""Host-driven browser maintenance: the periodic reaper tick + heartbeat.

The pool's :meth:`~ralphman.browser.pool.BrowserPool.reap_idle` and the
session manager's :meth:`~ralphman.browser.session.SessionManager.
reap_expired` are plain ticks; something must drive them. The host
seam is the scheduler's per-pass loop: this module's
:class:`BrowserHostMaintenance` is installed as the scheduler's
``maintenance_hook``, and each pass

* rate-limits the actual reaping work to ``interval`` seconds of the
  injected clock (the scheduler's own loop runs every poll second;
  reaping every second would be wasteful, and the TTLs are minutes),
* runs one :func:`~ralphman.browser.runtime.run_browser_maintenance`
  pass, and
* publishes the browser subsystem's health heartbeat onto the health
  bus (best-effort; a missing bus disables publishing entirely).

No thread is spawned: the hook runs on the scheduler thread, inside
the existing host loop, exactly as the goal's natural seam prescribes.
"""

from __future__ import annotations

import logging
from typing import Optional

try:  # package-qualified import (parent dir on sys.path)
    from shared.clock import Clock, RealClock
except ImportError:  # running with shared/ itself on sys.path
    from clock import Clock, RealClock

logger = logging.getLogger(__name__)

__all__ = [
    "BROWSER_SUBSYSTEM",
    "DEFAULT_MAINTENANCE_INTERVAL_SECONDS",
    "BrowserHostMaintenance",
]

#: The subsystem name the browser runtime publishes under on the
#: health bus (rendered generically by the health view).
BROWSER_SUBSYSTEM = "browser"

#: How often the reaper tick actually runs (seconds, virtual-time
#: friendly: measured on the injected clock, not wall time).
DEFAULT_MAINTENANCE_INTERVAL_SECONDS = 60.0


class BrowserHostMaintenance:
    """One scheduler-thread hook: reap periodically, publish health.

    Parameters
    ----------
    clock:
        Shared clock (``shared/clock.py`` protocol) driving the
        rate limit; tests inject ``FakeClock`` and advance it.
    interval:
        Minimum seconds between two reaping passes.
    health_bus:
        The health bus to publish onto; ``None`` disables publishing.
    """

    def __init__(
        self,
        *,
        clock: Optional[Clock] = None,
        interval: float = DEFAULT_MAINTENANCE_INTERVAL_SECONDS,
        health_bus=None,
    ) -> None:
        self._clock = clock or RealClock()
        self._interval = float(interval)
        self._health_bus = health_bus
        self._last_run_at: Optional[float] = None
        self._last_result: dict = {}

    def __call__(self) -> None:
        """One scheduler pass: maybe reap, always (cheap) publish."""
        now = self._clock.now()
        if (
            self._last_run_at is None
            or now - self._last_run_at >= self._interval
        ):
            self._last_run_at = now
            try:
                from ralphman.browser import runtime
                self._last_result = runtime.run_browser_maintenance()
            except Exception:
                logger.warning("browser maintenance pass failed",
                               exc_info=True)
                self._last_result = {}
        self._publish()

    @property
    def last_result(self) -> dict:
        """The last reaping pass's counts (test/inspection seam)."""
        return dict(self._last_result)

    # -- internals ---------------------------------------------------------

    def _publish(self) -> None:
        """Best-effort heartbeat publish; never affects the caller."""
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
            status = "degraded" if data["degraded"] else "healthy"
            HealthPublisher(self._health_bus, BROWSER_SUBSYSTEM).publish(
                status, **data)
        except Exception:
            logger.debug("browser health heartbeat publish failed",
                         exc_info=True)
