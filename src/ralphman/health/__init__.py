"""In-memory health-publishing bus for background subsystems.

Every background subsystem (consumers, watchdogs, schedulers, ...)
publishes a :class:`~ralphman.health.report.HealthReport` to the bus in
:mod:`ralphman.health.bus`; the aggregator in
:mod:`ralphman.health.aggregator` subscribes and turns the stream into
the snapshot the health endpoint and health screen read — including
staleness detection (a subsystem whose heartbeat goes quiet is
surfaced as ``wedged``). Subsystems are never polled directly by the
endpoint — they push, the bus remembers the latest report per
subsystem, and subscribers react.

The package is deliberately small: the bus, the report model, the
publisher base, and the aggregator. No endpoint, no frontend.
"""

try:
    from ralphman.health.aggregator import HealthAggregator
    from ralphman.health.bridge import HEALTH_CHANNEL, install_sse_bridge
    from ralphman.health.bus import (
        HealthBus, HealthPublisher, HealthReport)
except ImportError:  # running with ralphman/ itself on sys.path (server)
    from health.aggregator import HealthAggregator
    from health.bridge import HEALTH_CHANNEL, install_sse_bridge
    from health.bus import HealthBus, HealthPublisher, HealthReport

__all__ = ["HEALTH_CHANNEL", "HealthAggregator", "HealthBus",
           "HealthPublisher", "HealthReport", "install_sse_bridge"]
