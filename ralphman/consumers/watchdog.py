#!/usr/bin/env python3
"""Consumer liveness watchdog: dead consumer threads are revived.

A consumer thread that dies for any reason (an OS-level failure, a
future bug outside the ack-hardened pass policy) would otherwise stall
forever: ``ThreadedService.start()`` refuses to start a second thread
while the first is alive, and nothing ever checks liveness after the
thread exits. The durable queue accumulates rows, the cursor freezes,
and user-visible features stop with no error surfaced anywhere except
one critical log line at death time.

Design (decided per the goal)
-----------------------------

* **Registry** — every started :class:`~ralphman.threaded_service
  .ThreadedService` registers itself (in ``start()``) and deregisters
  (in ``stop()``) in a process-wide registry keyed by its thread name.
  The registry is guarded by one lock, so concurrent start/stop is
  safe. The watchdog itself is excluded (it must never watch itself).
* **Watchdog pass** — a dedicated :class:`ThreadedService` (its own
  daemon thread, not a scheduler tick: the scheduler deliberately does
  not share the base machinery) walks the registry every
  :data:`WATCHDOG_INTERVAL` seconds. For any registered service whose
  thread is not alive and whose stop event is NOT set, it logs a
  critical record naming the subsystem and restarts the thread via
  ``start()`` — same instance, fresh thread; the cursor state lives in
  the durable log, so no row is skipped or double-processed beyond the
  at-least-once contract.
* **Never restart a deliberate stop** — the stop event is the intent
  marker: a service stopped through ``stop()`` has the event set and is
  left alone (and deregistered anyway).
* **No restart storm** — at most one restart per subsystem per
  interval; a service that keeps dying gets escalating logging (the
  restart count per subsystem is reported in the log line).
* **Startup hygiene** — ``run_watchdog_pass()`` is called once at
  server start (after the consumers are wired) so a consumer that died
  during a previous shutdown race is revived immediately instead of
  after the first interval.
* **Stuck-chat sweep on the timer** — the same pass also runs
  ``chat_support.chat_classifier.sweep_stuck_chats`` (the chat subsystem's stuck
  state: a chat claimed by a dead thread is exactly that state).
  Decision (per the goal): the sweep runs on the watchdog's timer
  alongside the watchdog pass, NOT wired into the restart path — the
  sweep is subsystem-specific (chat classification), the watchdog is
  deliberately subsystem-agnostic, and the sweep is cheap and
  idempotent (one bounded pass per interval; a duplicate job loses the
  claim guard).
* **Observability** — the watchdog publishes a health heartbeat on
  the health bus after every pass (``healthy`` on a clean pass,
  ``degraded`` when the pass raised — the shared
  :class:`~ralphman.threaded_service.ThreadedService` loop owns the
  publish; this module supplies the payload: restart counters,
  registered-service count, and the max cursor lag across the
  monitored consumers). ``watchdog_status()`` stays as the
  diagnostics-surface view (surfaced through ``scheduler_status()``
  as ``watchdog``); the heartbeat is the bus-side twin of the same
  verdict, not a replacement.

Run with the server; tests: ``python -m unittest
ralphman.tests.consumer.test_consumer_watchdog -v``.
"""

from __future__ import annotations

import logging
import threading

try:
    from ralphman.threaded_service import ThreadedService
except ImportError:  # running with ralphman/ itself on sys.path (server)
    # Import through the SAME package name the consumers use, so the
    # base class is one module object even when both import styles
    # meet in one process. The package root is the parent of this
    # file's directory; add it to sys.path if it is not there yet.
    import os as _os
    import sys as _sys
    _pkg_root = _os.path.dirname(_os.path.dirname(
        _os.path.abspath(__file__)))
    if _pkg_root not in _sys.path:
        _sys.path.insert(0, _pkg_root)
    from ralphman.threaded_service import ThreadedService

from shared.clock import RealClock

#: How long the watchdog thread sleeps between registry passes
#: (seconds). Matches the coordinator's housekeeping cadence.
WATCHDOG_INTERVAL = 2.0

#: The watchdog's own thread name (excluded from the registry).
WATCHDOG_THREAD_NAME = "ralphman-consumer-watchdog"

#: The logger the watchdog reports through.
logger = logging.getLogger("ralphman.consumer-watchdog")

#: The process-wide clock the rate-limit gate reads (the clock seam:
#: default ``RealClock``; tests may override). Guarded by ``_clock_lock``.
_clock = RealClock()
_clock_lock = threading.Lock()


def set_clock(clock) -> None:
    """Override the module clock; pass ``None`` to reset to default.

    Test seam: lets a virtual clock drive the rate-limit gate so the
    interval expires without real sleeping. Not thread-safe to change
    concurrently with passes — set it during setup.
    """
    global _clock
    with _clock_lock:
        _clock = clock if clock is not None else RealClock()


def _default_clock():
    """The current module clock (one snapshot)."""
    with _clock_lock:
        return _clock

# The registry: thread name -> service. Guarded by ``_registry_lock``
# so concurrent start/stop (server boot, system_start/stop, the
# watchdog's own restarts) can never race the dict.
_registry: dict[str, ThreadedService] = {}
_registry_lock = threading.Lock()

# Per-subsystem restart bookkeeping: name -> (restart_count,
# last_restart_monotonic). Guarded by ``_stats_lock``.
_restart_stats: dict[str, tuple[int, float]] = {}
_stats_lock = threading.Lock()


def register_service(service: ThreadedService) -> None:
    """Add a started service to the watchdog registry (idempotent)."""
    with _registry_lock:
        _registry[service._thread_name] = service  # noqa: SLF001


def deregister_service(service: ThreadedService) -> None:
    """Remove a stopped service from the registry (idempotent)."""
    with _registry_lock:
        _registry.pop(service._thread_name, None)  # noqa: SLF001


def registered_services() -> list[ThreadedService]:
    """A snapshot of the registered services (registry order)."""
    with _registry_lock:
        return list(_registry.values())


def reset_watchdog_state() -> None:
    """Clear the registry and the restart counters.

    Test-only seam: keeps one test class's services from leaking into
    the next class's registry (the production process never calls this).
    """
    with _registry_lock:
        _registry.clear()
    with _stats_lock:
        _restart_stats.clear()
    # The clock seam resets with the rest of the module state so one
    # test's virtual clock never leaks into the next class.
    set_clock(None)


def watchdog_status() -> dict:
    """The watchdog's verdict for the diagnostics surface.

    ``restarts``: total restarts performed; ``bySubsystem``: the
    per-subsystem restart counts; ``lastRestartAt``: the epoch time of
    the most recent restart (None when never restarted).
    """
    with _stats_lock:
        by_subsystem = {name: count for name, (count, _)
                        in _restart_stats.items()}
        last = max((ts for (_, ts) in _restart_stats.values()),
                   default=None)
    return {
        "restarts": sum(by_subsystem.values()),
        "bySubsystem": by_subsystem,
        "lastRestartAt": last,
    }


def run_watchdog_pass() -> list[str]:
    """One watchdog pass: restart every dead-but-wanted consumer.

    Returns the list of restarted subsystem names. A service is
    restarted only when its thread is not alive AND its stop event is
    not set (a deliberate stop is never restarted). Restarts are
    rate-limited to one per subsystem per interval; a service that
    keeps dying gets escalating logging instead of a restart storm.
    """
    restarted = []
    for service in registered_services():
        name = service._thread_name  # noqa: SLF001
        if service.is_running:
            continue
        if service._stop_event.is_set():  # noqa: SLF001
            continue  # deliberately stopped: never restart
        if not _allow_restart(name, clock=_default_clock()):
            continue  # rate-limited: at most one restart per interval
        logger.critical(
            "%s: consumer thread is dead but the service was not "
            "stopped — restarting it (restart #%d for this subsystem)",
            name, _restart_count(name))
        try:
            service.start()
        except Exception:  # noqa: BLE001 - the watchdog must survive
            logger.critical("%s: watchdog restart failed", name,
                            exc_info=True)
            continue
        restarted.append(name)
    return restarted


def _allow_restart(name: str, clock=None) -> bool:
    """Rate-limit gate: True when a restart for ``name`` is allowed.

    At most one restart per subsystem per :data:`WATCHDOG_INTERVAL`;
    the per-subsystem restart counter is bumped when allowed. ``clock``
    is the clock seam (default :class:`~shared.clock.RealClock`);
    tests inject a virtual clock to expire the interval without real
    sleeping.
    """
    now = (clock or _default_clock()).monotonic()
    with _stats_lock:
        count, last = _restart_stats.get(name, (0, 0.0))
        if last and now - last < WATCHDOG_INTERVAL:
            return False
        _restart_stats[name] = (count + 1, now)
        return True


def _restart_count(name: str) -> int:
    """The current restart count for ``name`` (for the log line)."""
    with _stats_lock:
        count, _ = _restart_stats.get(name, (0, 0.0))
        return count


class ConsumerWatchdog(ThreadedService):
    """The periodic liveness check: a :class:`ThreadedService` of its own.

    Its work pass is :func:`run_watchdog_pass` plus the stuck-chat
    sweep (:func:`run_stuck_chat_sweep`); it is excluded from the
    registry (the watchdog never watches itself). The process-wide
    singleton lives in ``paths.consumer_watchdog`` (built by
    ``scheduler_service.start_watchdog``) so ``configure()`` and the
    shutdown drain can stop it.
    """

    def __init__(self, poll_interval: float = WATCHDOG_INTERVAL,
                 health_bus=None):
        super().__init__(name=WATCHDOG_THREAD_NAME,
                         poll_interval=poll_interval,
                         abandon_log="consumer watchdog",
                         health_bus=health_bus)

    def _work_once(self) -> None:
        run_watchdog_pass()
        run_stuck_chat_sweep()

    def _health_data(self) -> dict:
        """The heartbeat payload: restart counters and monitored lag.

        Cheap reads only (in-memory counters plus one cursor lookup
        per registered consumer); a lookup failure degrades to
        ``None`` fields rather than breaking the pass. ``monitored_lag``
        is the max behind-ness across the monitored consumers: the
        highest unexported event seq minus that consumer's cursor.
        """
        status = watchdog_status()
        data = {
            "restart_count": status["restarts"],
            "last_restart": status["lastRestartAt"],
            "registered_services": len(registered_services()),
            "monitored_lag": None,
        }
        try:
            import events_log
            log = events_log.get_default_log()
            if log is not None:
                latest = log.latest_seq()
                lags = []
                for service in registered_services():
                    cursor = log.get_cursor(service._thread_name)  # noqa: SLF001
                    lags.append(max(0, latest - cursor))
                if lags:
                    data["monitored_lag"] = max(lags)
        except Exception:  # noqa: BLE001 - health data is informational
            logger.debug("consumer watchdog: health data lookup failed",
                         exc_info=True)
        return data


def run_stuck_chat_sweep() -> list[str]:
    """One bounded stuck-chat sweep for the chat subsystem.

    Delegates to :func:`chat_support.chat_classifier.sweep_stuck_chats` against the
    module-level chat store and the default durable log. Called from
    the watchdog's timer pass (and once at server start, right after
    the startup watchdog pass). A failure is logged and swallowed: the
    watchdog must survive a broken sweep, and the sweep itself is
    idempotent (the next pass retries).
    """
    try:
        from ralphman.chat_support import chat_classifier
        import paths
        return chat_classifier.sweep_stuck_chats(paths.get_chat_store())
    except Exception:  # noqa: BLE001 - the watchdog must survive
        logger.error("consumer watchdog: stuck-chat sweep failed",
                     exc_info=True)
        return []
