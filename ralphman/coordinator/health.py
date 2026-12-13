#!/usr/bin/env python3
"""Health publishing for the coordinator's housekeeping thread.

The coordinator is a raw ``threading.Thread`` service (not a
:class:`~ralphman.threaded_service.ThreadedService`), so it does not
share the consumers' heartbeat loop — the publish helper below is
called from its own housekeeping loop instead.

Design decisions (settled, mirroring :mod:`ralphman.scheduler_health`):

* **The watchdog registry is deliberately NOT used.** The watchdog's
  restart logic assumes :class:`ThreadedService` semantics; the
  coordinator's crash policy is log-and-reraise with startup recovery
  (:meth:`Coordinator.recover`), and auto-restarting it would change
  that contract. The health bus makes a dead or wedged coordinator
  *visible*; keeping it *non-recoverable* preserves the deliberate
  death semantics.
* **Publishing is best-effort and additive.** A missing bus is a
  no-op; a failed publish is logged at debug and swallowed — the
  housekeeping loop's control flow is identical with or without
  health wiring.
"""

from __future__ import annotations

import logging

try:  # package-qualified import (parent dir on sys.path)
    from ralphman.health.bus import HealthPublisher
except ImportError:  # running with ralphman/ itself on sys.path (server)
    from health.bus import HealthPublisher

logger = logging.getLogger("ralphman.health")

#: The subsystem name the coordinator publishes under (the thread name
#: with the ``ralphman-`` prefix stripped, matching the consumers).
COORDINATOR_SUBSYSTEM = "coordinator"


def publish_coordinator_heartbeat(coordinator, status: str,
                                  error: str | None = None) -> None:
    """Best-effort heartbeat publish for the coordinator; never raises.

    ``status`` is ``healthy`` on a clean housekeeping pass and
    ``degraded`` when a pass step raised (the error detail rides along
    in the payload). A missing bus (``coordinator.health_bus is
    None``) disables publishing entirely.
    """
    bus = getattr(coordinator, "health_bus", None)
    if bus is None:
        return
    try:
        data = coordinator._health_data()
        if error is not None:
            data["error"] = error
        HealthPublisher(bus, COORDINATOR_SUBSYSTEM).publish(status, **data)
    except Exception:  # noqa: BLE001 - publishing never affects the loop
        logger.debug("coordinator: health heartbeat publish failed",
                     exc_info=True)


def coordinator_health_data(coordinator) -> dict:
    """The heartbeat payload: cheap reads only, no side effects.

    Surfaces the coordinator's liveness and position:

    * ``is_running`` — the housekeeping thread is alive;
    * ``current_feature_id`` — the feature whose pipeline run is in
      flight (if any);
    * ``current_run_id`` — the in-flight pipeline run's id (if any);
    * ``refresh_interval`` — the configured housekeeping interval;
    * ``passes_completed`` — housekeeping passes since the
      coordinator was constructed.
    """
    return {
        "is_running": coordinator.is_running,
        "current_feature_id": coordinator.current_feature_id,
        "current_run_id": getattr(coordinator, "_current_run_id", None),
        "refresh_interval": getattr(coordinator, "_refresh_interval", None),
        "passes_completed": getattr(coordinator, "_passes_completed", 0),
    }
