"""The in-memory health publish/subscribe bus and publisher base.

Design
------

* **Publishers** register a subsystem name and publish
  :class:`~ralphman.health.report.HealthReport` objects. Publishing is
  cheap and non-blocking: the bus lock is held only long enough to
  record the latest report and copy the subscriber list — never while
  calling subscriber callbacks.
* **Subscribers** register a callback and receive every published
  report. Callbacks run on the *publishing* thread, so a slow
  subscriber delays its own processing but never blocks other
  publishers: each publish dispatches callbacks on its own daemon
  worker thread, so a blocked subscriber cannot hold up the
  publisher or any other publish.
* The bus keeps the **latest report per subsystem** in memory, so a
  late subscriber can call :meth:`HealthBus.snapshot` to see current
  state without waiting for the next publish.

Thread-safety: publishers run on consumer threads; subscribers may run
on their own threads or the request thread. All bus state is guarded by
a single :class:`threading.Lock`.

Staleness detection (flagging a subsystem ``wedged`` when its
heartbeat goes quiet) is deliberately *not* here — it lives in the
aggregator that consumes this bus.
"""

import logging
import threading
import time
from typing import Optional
from collections.abc import Callable

try:  # package-qualified import (parent dir on sys.path)
    from ralphman.health.report import HealthReport
except ImportError:  # running with ralphman/ itself on sys.path
    from health.report import HealthReport

logger = logging.getLogger(__name__)

#: Subscriber callback signature: ``callback(report) -> None``.
Subscriber = Callable[[HealthReport], None]


class HealthBus:
    """In-memory publish/subscribe bus for health reports."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._latest: dict[str, HealthReport] = {}
        self._subscribers: list[Subscriber] = []
        self._dispatching = 0
        self._dispatch_idle = threading.Condition(self._lock)

    def subscribe(self, callback: Subscriber) -> None:
        """Register ``callback`` to receive every published report.

        The callback runs on the publishing thread; keep it fast or
        hand the report to your own queue.
        """
        with self._lock:
            self._subscribers.append(callback)

    def unsubscribe(self, callback: Subscriber) -> None:
        """Remove a previously registered callback (idempotent)."""
        with self._lock:
            try:
                self._subscribers.remove(callback)
            except ValueError:
                pass

    def publish(self, report: HealthReport) -> None:
        """Record ``report`` as the subsystem's latest and fan it out.

        The lock is held only for the bookkeeping and the subscriber
        list copy; callbacks are dispatched on a daemon worker thread,
        so a slow subscriber never holds up this publisher or any
        other publisher.
        """
        with self._lock:
            self._latest[report.subsystem] = report
            subscribers = list(self._subscribers)
            self._dispatching += 1
        worker = threading.Thread(
            target=self._dispatch,
            args=(subscribers, report),
            daemon=True,
        )
        worker.start()

    def _dispatch(self, subscribers: list[Subscriber], report: HealthReport) -> None:
        """Run subscriber callbacks off the publishing thread.

        A failing subscriber is logged and does not affect other
        subscribers or the bus itself.
        """
        try:
            for callback in subscribers:
                try:
                    callback(report)
                except Exception:
                    logger.warning(
                        "health subscriber failed for %s",
                        report.subsystem,
                        exc_info=True,
                    )
        finally:
            with self._lock:
                self._dispatching -= 1
                self._dispatch_idle.notify_all()

    def wait_idle(self, timeout: float | None = None) -> bool:
        """Block until every in-flight dispatch has finished.

        Returns ``True`` if the bus went idle within ``timeout``.
        Intended for tests and orderly shutdown; production callers
        never need it.
        """
        with self._lock:
            return self._dispatch_idle.wait_for(lambda: self._dispatching == 0, timeout)

    def latest(self, subsystem: str) -> HealthReport | None:
        """The most recent report for ``subsystem``, or ``None``."""
        with self._lock:
            return self._latest.get(subsystem)

    def snapshot(self) -> dict[str, HealthReport]:
        """A copy of the latest report per subsystem.

        Suitable for a late subscriber (or the health endpoint) that
        wants current state without waiting for the next publish.
        """
        with self._lock:
            return dict(self._latest)


class HealthPublisher:
    """Base helper a subsystem uses to publish onto a :class:`HealthBus`.

    Wraps bus registration and provides :meth:`publish` /
    :meth:`heartbeat` conveniences that build a
    :class:`~ralphman.health.report.HealthReport` stamped with the
    current time. Subsystems call :meth:`heartbeat` on each work pass
    so a silent publisher is detectable by the aggregator.
    """

    def __init__(self, bus: HealthBus, subsystem: str) -> None:
        self.bus = bus
        self.subsystem = subsystem

    def publish(self, status: str, **data) -> HealthReport:
        """Build a report with the current timestamp and publish it.

        ``status`` is passed through verbatim — known values are
        ``healthy`` / ``degraded`` / ``wedged``, but unknown ones are
        preserved. Keyword arguments become the report's arbitrary
        ``data`` payload.
        """
        report = HealthReport(
            subsystem=self.subsystem,
            status=status,
            published_at=time.time(),
            data=dict(data),
        )
        self.bus.publish(report)
        return report

    def heartbeat(self, **data) -> HealthReport:
        """Publish ``healthy`` with the given data (a work-pass ping)."""
        return self.publish("healthy", **data)
