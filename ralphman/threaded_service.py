#!/usr/bin/env python3
"""The shared daemon-thread lifecycle for the long-running services.

Four services run as dedicated daemon threads inside the server process
and share one lifecycle shape:

* :class:`~ralphman.chat_consumer.ChatConsumer`;
* :class:`~ralphman.pipeline_consumer.PipelineConsumer`;
* :class:`~ralphman.log_exporter.LogExporter`;
* :class:`~ralphman.watch_dispatcher.WatchDispatcher`.

This module captures only what is truly shared:

* ``is_running`` — the thread-alive check;
* ``start()`` — lock, no-op when alive, clear the stop event, spawn a
  named daemon thread targeting :meth:`ThreadedService._run`;
* ``stop(timeout)`` — set the stop event, bounded join, abandon-with-log
  when the thread survives the grace period, clear the thread
  under the lock;
* ``_run()`` — the poll loop: ``while not stop_event.is_set():`` try
  :meth:`_work_once` / except pass / ``stop_event.wait(interval)``;
* the health heartbeat — after every work pass the loop publishes a
  health report (``healthy`` on a clean pass, ``degraded`` when the
  pass raised) when a health bus is available, so a wedged thread is
  detectable by the aggregator even though ``is_alive()`` still
  passes. Publishing is best-effort and never changes the loop's
  control flow.
* the liveness registry — ``start()`` registers the service with
  :mod:`~ralphman.consumer_watchdog` and ``stop()`` deregisters it, so
  a thread that dies for any reason is revived by the watchdog.

The legitimate per-service differences are hooks, not copies:

* :meth:`_work_once` — the per-pass work (``consume_once`` /
  ``flush_once``);
* :meth:`_on_starting` — runs under the lock before the thread spawns
  (the watch dispatcher's delivery replay);
* :meth:`_on_stopped` — runs after the thread is cleared (the log
  exporter's final flush);
* ``abandon_log`` — the label used in the bounded-drain abandonment
  message; ``None`` disables the abandonment log entirely
  (the log exporter never logged it).

The scheduler (``ralphman/scheduler.py``) deliberately does NOT use
this base: its ``_run`` is a card-pick/run/apply lifecycle rather than
the poll-and-work loop, its ``stop()`` cancels an in-flight loop worker
before joining, and it never logs abandonment — forcing it in would
contort the design.
"""

from __future__ import annotations

import logging
import sys
import threading

# The watchdog module is imported lazily (inside ``start()``/``stop()``)
# rather than at module load: ``consumer_watchdog`` imports this module
# for its base class, so a top-level import here would be circular.
# The lazy import always goes through the SAME package name the
# consumers use, so the registry is one module object even when both
# import styles meet in one process (a bare ``import consumer_watchdog``
# would create a second, separate registry).


def _watchdog_module():
    """The watchdog module, imported through the canonical package name."""
    import os as _os
    import sys as _sys
    try:
        from ralphman import consumer_watchdog as _cw
        return _cw
    except ImportError:
        # Running with ralphman/ itself on sys.path (server): add the
        # package root (the parent of this file's directory) and import
        # through the package anyway.
        _pkg_root = _os.path.dirname(_os.path.dirname(
            _os.path.abspath(__file__)))
        if _pkg_root not in _sys.path:
            _sys.path.insert(0, _pkg_root)
        from ralphman import consumer_watchdog as _cw
        return _cw


class ThreadedService:
    """Base class for the daemon-thread services.

    ``name`` is the thread name (e.g. ``ralphman-chat-consumer``);
    ``poll_interval`` the seconds between work passes; ``abandon_log``
    the label for the bounded-drain abandonment message (``None``
    disables it). Subclasses implement :meth:`_work_once` and override
    the hooks as needed.
    """

    def __init__(self, name: str, poll_interval: float,
                 abandon_log: str | None = None, health_bus=None):
        self._thread_name = name
        self._poll_interval = poll_interval
        self._abandon_log = abandon_log
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        # The health bus this service publishes its per-pass heartbeat
        # onto (``None`` disables publishing). Subsystems that publish
        # supply it at construction; the rest stay silent until their
        # wiring lands.
        self._health_bus = health_bus

    # -- health publishing ---------------------------------------------------

    def _health_subsystem(self) -> str:
        """The subsystem name used for health reports.

        Same label the loop logs under: the thread name with the
        ``ralphman-`` prefix stripped (e.g. ``chat-consumer``).
        """
        subsystem = self._thread_name
        if subsystem.startswith("ralphman-"):
            subsystem = subsystem[len("ralphman-"):]
        return subsystem

    def _health_data(self) -> dict:
        """The per-subsystem heartbeat payload (default: empty).

        Subclasses override this to surface their own cheap counters
        (cursor, lag, last processed id, ...). Called on the service
        thread after each work pass; keep it fast and side-effect free.
        """
        return {}

    def _publish_heartbeat(self, status: str, error: str | None = None) -> None:
        """Best-effort heartbeat publish; never affects the loop.

        Publishing is additive: a missing bus is a no-op, and a failed
        publish is logged at debug and swallowed — the work loop's
        control flow is identical with or without health wiring.
        """
        bus = self._health_bus
        if bus is None:
            return
        try:
            try:
                from ralphman.health.bus import HealthPublisher
            except ImportError:
                # Running with ralphman/ itself on sys.path (server).
                import os as _os
                _pkg_root = _os.path.dirname(_os.path.dirname(
                    _os.path.abspath(__file__)))
                if _pkg_root not in sys.path:
                    sys.path.insert(0, _pkg_root)
                from ralphman.health.bus import HealthPublisher
            data = self._health_data()
            if error is not None:
                data["error"] = error
            HealthPublisher(bus, self._health_subsystem()).publish(
                status, **data)
        except Exception:
            logging.getLogger("ralphman.health").debug(
                "%s: health heartbeat publish failed",
                self._thread_name, exc_info=True)

    # -- lifecycle ----------------------------------------------------------

    @property
    def is_running(self) -> bool:
        """True while the service thread is alive."""
        thread = self._thread
        return thread is not None and thread.is_alive()

    def start(self) -> None:
        """Start the service thread. No-op when already running."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._on_starting()
            self._thread = threading.Thread(
                target=self._run, name=self._thread_name, daemon=True)
            self._thread.start()
            # Liveness registry: the watchdog revives this service if
            # its thread ever dies (the watchdog itself is excluded —
            # it never watches itself).
            watchdog = _watchdog_module()
            if self._thread_name != watchdog.WATCHDOG_THREAD_NAME:
                watchdog.register_service(self)

    def stop(self, timeout: float | None = None) -> None:
        """Stop the service thread. Safe to call when not running.

        The thread checks the stop event between passes, so an
        in-flight work pass finishes before the thread exits. The join
        is bounded: a thread still alive after the grace
        period is abandoned (logged) — shutdown must never block on a
        service that ignores its stop event.
        """
        self._stop_event.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout)
            if thread.is_alive() and self._abandon_log is not None:
                print("%s: thread still running after the "
                      "bounded drain (%.1fs); abandoning it (daemon thread, "
                      "it exits on its own)." % (self._abandon_log, timeout),
                      file=sys.stderr, flush=True)
        with self._lock:
            self._thread = None
        # Deregister: a deliberately stopped service is never revived
        # by the watchdog (the stop event stays set as the intent
        # marker; the registry removal is the belt to that braces).
        _watchdog_module().deregister_service(self)
        self._on_stopped()

    # -- hooks ----------------------------------------------------------------

    def _work_once(self) -> None:
        """One work pass. Subclasses implement this."""
        raise NotImplementedError

    def _on_starting(self) -> None:
        """Runs under the lock before the thread spawns (default: none)."""

    def _on_stopped(self) -> None:
        """Runs after the thread is cleared (default: none)."""

    def _run(self) -> None:
        """The service thread body: work, sleep, repeat.

        Survival policy (the thread only dies on stop): the loop
        survives a single bad work pass — the per-pass ``except``
        below is the existing contract (a poisoned event must not wedge
        the consumer) and the swallow is never silent: a raising pass
        is logged at error level with the subsystem name and traceback.
        A ``BaseException`` escape from a pass (e.g. a handler that
        raises ``KeyboardInterrupt``-like) is logged at critical level
        and the loop keeps going — the thread exits only when the stop
        event is set. Nothing outside the stop path can kill the
        consumer thread, so the cursor can never freeze silently.
        """
        # Strip the "ralphman-" thread-name prefix so the logger name
        # matches the module loggers ("ralphman.chat-consumer", ...).
        subsystem = self._health_subsystem()
        logger = logging.getLogger("ralphman.%s" % subsystem)
        while not self._stop_event.is_set():
            error = None
            try:
                self._work_once()
            except Exception as exc:
                logger.error("%s: work pass raised",
                             self._abandon_log or self._thread_name,
                             exc_info=True)
                error = "%s: %s" % (type(exc).__name__, exc)
            except BaseException as exc:
                # Policy (a): a BaseException escape is a pass-level
                # failure too — log critical, keep looping. The thread
                # only dies on stop, so a poisoned pass can never
                # freeze the cursor silently.
                logger.critical("%s: work pass raised BaseException",
                                self._abandon_log or self._thread_name,
                                exc_info=True)
                error = "%s: %s" % (type(exc).__name__, exc)
            # Heartbeat after every pass: a clean pass publishes
            # ``healthy``, a raising pass publishes ``degraded`` with
            # the error detail. A pass that wedges (never returns)
            # stops the heartbeats — that silence is what the
            # aggregator flags as ``wedged``.
            self._publish_heartbeat(
                "degraded" if error is not None else "healthy",
                error=error)
            if self._stop_event.wait(self._poll_interval):
                break