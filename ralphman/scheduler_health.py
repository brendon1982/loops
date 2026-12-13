#!/usr/bin/env python3
"""Health publishing for the scheduler thread.

Extracted from :mod:`scheduler` so the module stays under the 500-line
limit (AGENTS.md). The scheduler is a raw ``threading.Thread`` service
(not a :class:`~ralphman.threaded_service.ThreadedService`), so it does
not share the consumers' heartbeat loop — the publish helpers below are
called from its own loop instead.

Design decisions (settled):

* **Per-iteration loop workers are surfaced as data, not published
  separately.** The scheduler spawns a short-lived worker thread per
  card run; publishing health for those would flood the bus with
  subsystems that live for seconds. Instead the heartbeat payload
  carries ``loop_worker_alive`` — a wedged loop worker (the scheduler
  thread blocked in ``worker.join()``) shows up as a quiet heartbeat
  with ``loop_worker_alive: true``, which the aggregator flags as
  ``wedged``. That distinguishes "the loop is stuck" from "the
  scheduler thread is stuck" without extra subsystems.
* **The watchdog registry is deliberately NOT used.** The watchdog's
  restart logic assumes :class:`ThreadedService` semantics (a
  ``_work_once`` pass, a stop event, deregistration on ``stop()``);
  the scheduler's crash policy is log-and-reraise with startup
  recovery, and auto-restarting it would change that contract. The
  health bus makes a dead or wedged scheduler *visible*; keeping it
  *non-recoverable* preserves the deliberate death semantics.
* **Publishing is best-effort and additive.** A missing bus is a
  no-op; a failed publish is logged at debug and swallowed — the
  scheduler's control flow is identical with or without health wiring.
"""

from __future__ import annotations

import logging

try:  # package-qualified import (parent dir on sys.path)
    from ralphman.health.bus import HealthPublisher
except ImportError:  # running with ralphman/ itself on sys.path (server)
    from health.bus import HealthPublisher

logger = logging.getLogger("ralphman.health")

#: The subsystem name the scheduler publishes under (the thread name
#: with the ``ralphman-`` prefix stripped, matching the consumers).
SCHEDULER_SUBSYSTEM = "scheduler"


def publish_scheduler_heartbeat(scheduler, status: str,
                                error: str | None = None) -> None:
    """Best-effort heartbeat publish for the scheduler; never raises.

    ``status`` is ``healthy`` on a clean loop pass and ``degraded``
    when the pass raised (the error detail rides along in the payload).
    A missing bus (``scheduler.health_bus is None``) disables
    publishing entirely.
    """
    bus = getattr(scheduler, "health_bus", None)
    if bus is None:
        return
    try:
        data = scheduler._health_data()
        if error is not None:
            data["error"] = error
        HealthPublisher(bus, SCHEDULER_SUBSYSTEM).publish(status, **data)
    except Exception:  # noqa: BLE001 - publishing never affects the loop
        logger.debug("scheduler: health heartbeat publish failed",
                     exc_info=True)


def scheduler_health_data(scheduler) -> dict:
    """The heartbeat payload: cheap reads only, no side effects.

    Surfaces the scheduler's liveness and position:

    * ``is_running`` — the scheduler thread is alive;
    * ``current_card_id`` — the card whose loop is in flight (if any);
    * ``loop_worker_alive`` — the per-iteration loop worker thread is
      alive (a wedged worker blocks the scheduler thread in its join,
      so the heartbeat goes quiet while this stays true);
    * ``cards_completed`` / ``cards_failed`` — lifecycle counters
      since the scheduler was constructed.

    The scheduler does not read from a queue, so there is no cursor to
    surface.
    """
    return {
        "is_running": scheduler.is_running,
        "current_card_id": scheduler.current_card_id,
        "loop_worker_alive": _worker_alive(scheduler),
        "cards_completed": getattr(scheduler, "_cards_completed", 0),
        "cards_failed": getattr(scheduler, "_cards_failed", 0),
    }


def _worker_alive(scheduler) -> bool:
    """Whether the per-iteration loop worker thread is alive."""
    worker = getattr(scheduler, "_worker", None)
    return worker is not None and worker.is_alive()
