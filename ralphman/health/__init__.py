"""In-memory health-publishing bus for background subsystems.

Every background subsystem (consumers, watchdogs, schedulers, ...)
publishes a :class:`~ralphman.health.report.HealthReport` to the bus in
:mod:`ralphman.health.bus`; the aggregator (a separate concern)
subscribes and turns the stream into the snapshot the health endpoint
and health screen read. Subsystems are never polled directly by the
endpoint — they push, the bus remembers the latest report per
subsystem, and subscribers react.

The package is deliberately small: the bus, the report model, and the
publisher base. No endpoint, no frontend, no staleness logic.
"""

from health.bus import HealthBus, HealthPublisher, HealthReport

__all__ = ["HealthBus", "HealthPublisher", "HealthReport"]
