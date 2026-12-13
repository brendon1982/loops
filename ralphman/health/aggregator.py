"""The health aggregator: latest-report-per-subsystem with staleness.

Subscribes to a :class:`~ralphman.health.bus.HealthBus`, keeps the
latest :class:`~ralphman.health.report.HealthReport` per subsystem in
memory, and derives the snapshot the health endpoint serves:

* **Latest report per subsystem** — every publish replaces the stored
  report for that subsystem.
* **Staleness detection** — a subsystem whose heartbeat has gone quiet
  (no publish within its staleness threshold) is surfaced as
  ``wedged`` even if its last reported status was ``healthy``. This is
  the mechanism that catches a zombie consumer: the consumer publishes
  a heartbeat each work pass; when it wedges, heartbeats stop, and the
  aggregator flags it. Thresholds are per-subsystem configurable with a
  sensible default.
* **Aggregate verdict** — ``wedged`` if any subsystem is wedged (or
  stale), else ``degraded`` if any is degraded, else ``healthy``. An
  empty snapshot is ``healthy`` (nothing has reported a problem).

Thread-safety: publisher threads write through the bus dispatch while
the request thread reads. A single lock guards the report map and is
held only for the bookkeeping and the shallow copy — snapshot reads
never call into a subsystem or hold the lock across slow work.
"""

import logging
import threading
import time
from typing import Any, Dict, Optional

try:  # package-qualified import (parent dir on sys.path)
    from ralphman.health.bus import HealthBus
    from ralphman.health.report import (
        HealthReport,
        STATUS_DEGRADED,
        STATUS_HEALTHY,
        STATUS_WEDGED,
    )
except ImportError:  # running with ralphman/ itself on sys.path
    from health.bus import HealthBus
    from health.report import (
        HealthReport,
        STATUS_DEGRADED,
        STATUS_HEALTHY,
        STATUS_WEDGED,
    )

logger = logging.getLogger(__name__)

#: Default staleness threshold (seconds) for a subsystem with no
#: explicit override. A subsystem that publishes nothing for this long
#: is surfaced as ``wedged``.
DEFAULT_STALE_AFTER = 120.0


class HealthAggregator:
    """Keeps the latest health report per subsystem and flags staleness.

    Args:
        bus: The :class:`HealthBus` to subscribe to. The aggregator
            subscribes immediately in ``__init__``.
        stale_after: Default staleness threshold in seconds for
            subsystems without an explicit override.
        stale_thresholds: Optional per-subsystem overrides
            (``{subsystem: seconds}``). A subsystem that legitimately
            runs a long pass can be given a larger threshold so it is
            not flagged prematurely.
        now: Clock function (defaults to :func:`time.time`); tests may
            inject a controllable clock.
    """

    def __init__(self, bus: HealthBus,
                 stale_after: float = DEFAULT_STALE_AFTER,
                 stale_thresholds: Optional[Dict[str, float]] = None,
                 now=time.time) -> None:
        self._lock = threading.Lock()
        self._latest: Dict[str, HealthReport] = {}
        self._bus = bus
        self._stale_after = float(stale_after)
        self._stale_thresholds = dict(stale_thresholds or {})
        self._now = now
        bus.subscribe(self._on_report)

    # -- bus subscription ---------------------------------------------------

    def _on_report(self, report: HealthReport) -> None:
        """Store ``report`` as the subsystem's latest (bus callback).

        Runs on the bus dispatch thread; the lock is held only for the
        dict assignment.
        """
        with self._lock:
            self._latest[report.subsystem] = report

    # -- configuration ------------------------------------------------------

    def set_stale_threshold(self, subsystem: str, seconds: float) -> None:
        """Set (or replace) the staleness threshold for ``subsystem``."""
        with self._lock:
            self._stale_thresholds[subsystem] = float(seconds)

    def stale_threshold(self, subsystem: str) -> float:
        """The effective staleness threshold for ``subsystem``."""
        with self._lock:
            return self._stale_thresholds.get(subsystem, self._stale_after)

    # -- snapshot -----------------------------------------------------------

    def snapshot(self) -> Dict[str, Any]:
        """The full health snapshot: per-subsystem views + verdict.

        Shape (stable and self-describing so a frontend can render
        arbitrary ``data`` keys generically)::

            {
              "status": "healthy" | "degraded" | "wedged",
              "generated_at": <unix seconds>,
              "subsystems": {
                "<name>": {
                  "status": "<reported status>",
                  "published_at": <unix seconds>,
                  "stale_threshold": <seconds>,
                  "stale": <bool>,
                  "effective_status": "<reported or 'wedged' if stale>",
                  "data": {...arbitrary payload...},
                },
                ...
              },
            }

        Each view also carries the effective ``stale_threshold`` (seconds)
        so a frontend can show how much headroom remains before the
        subsystem would be flagged.

        A subsystem whose last publish is older than its staleness
        threshold gets ``stale: True`` and ``effective_status:
        "wedged"`` regardless of its last reported status. The
        aggregate ``status`` is ``wedged`` if any subsystem is wedged
        or stale, else ``degraded`` if any is degraded, else
        ``healthy`` (an empty snapshot is ``healthy``).
        """
        with self._lock:
            reports = dict(self._latest)
            thresholds = dict(self._stale_thresholds)
            default_threshold = self._stale_after
        now = self._now()
        subsystems: Dict[str, Any] = {}
        for name, report in reports.items():
            threshold = thresholds.get(name, default_threshold)
            stale = (now - report.published_at) > threshold
            effective = STATUS_WEDGED if stale else report.status
            subsystems[name] = {
                "status": report.status,
                "published_at": report.published_at,
                "stale_threshold": threshold,
                "stale": stale,
                "effective_status": effective,
                "data": report.data,
            }
        return {
            "status": self._verdict(subsystems),
            "generated_at": now,
            "subsystems": subsystems,
        }

    @staticmethod
    def _verdict(subsystems: Dict[str, Any]) -> str:
        """Derive the aggregate verdict from per-subsystem views."""
        statuses = [view["effective_status"] for view in subsystems.values()]
        if STATUS_WEDGED in statuses:
            return STATUS_WEDGED
        if STATUS_DEGRADED in statuses:
            return STATUS_DEGRADED
        return STATUS_HEALTHY
