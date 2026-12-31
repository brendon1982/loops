"""Bridge: health-bus publishes to the SSE ``health`` channel.

The health screen stays live without polling: every report that lands
on the health bus (via the aggregator's bus subscription) is
re-published onto the SSE event bus as a lightweight
``health_updated`` signal. The payload is deliberately small — the
aggregate verdict and a per-subsystem status map — NOT the arbitrary
``data`` blobs: the client refetches the full snapshot from
``GET /api/health`` on receipt (the server-authoritative
refetch-on-event template, see ``docs/live-updates.md``).

Seam choice: the aggregator's observer hook (``add_observer``) is the
bridge's seam rather than a second ``HealthBus.subscribe``. The
aggregator stores the report before notifying observers, so the
snapshot behind the refetch is always current when the client sees the
event; and a failing bridge cannot disturb the aggregator itself
(its observer notification logs and moves on).

Wiring lives in the bridge (``install_sse_bridge``) rather than in the
aggregator, so the health package never imports the SSE/event bus at
module level and stays testable in isolation.
"""

from __future__ import annotations

import logging

try:  # package-qualified import (parent dir on sys.path)
    from ralphman.health.aggregator import HealthAggregator
    from ralphman.health.report import HealthReport
except ImportError:  # running with ralphman/ itself on sys.path
    from health.aggregator import HealthAggregator
    from health.report import HealthReport

logger = logging.getLogger(__name__)

#: The SSE channel name for health events. The health screen attaches
#: ``channel=health`` while its view is shown (see static/js/health-view.js).
HEALTH_CHANNEL = "health"

#: The event type published on :data:`HEALTH_CHANNEL` for every report.
HEALTH_UPDATED_EVENT = "health_updated"


def summary_payload(report: HealthReport) -> dict:
    """The lightweight ``health_updated`` payload for ``report``.

    Only status information crosses the wire: the client refetches the
    full snapshot from ``GET /api/health``. The per-subsystem map uses
    the aggregator's *effective* status rule (staleness aside — the
    report here is fresh by construction) so the signal and the
    refetched snapshot agree.
    """
    return {
        "subsystem": report.subsystem,
        "status": report.status,
    }


def publish_updated(report: HealthReport, sse_bus) -> None:
    """Publish the lightweight ``health_updated`` signal on the SSE bus.

    Best-effort: a failure here is logged at debug and never propagates
    to the publishing subsystem (AGENTS.md failure-logging discipline —
    the health screen simply misses one live update and picks the new
    state up on its next show or Refresh).
    """
    try:
        sse_bus.publish(
            HEALTH_CHANNEL,
            HEALTH_UPDATED_EVENT,
            summary_payload(report),
        )
    except Exception:
        logger.debug(
            "failed to publish %s on the %r SSE channel",
            HEALTH_UPDATED_EVENT, HEALTH_CHANNEL, exc_info=True)


def install_sse_bridge(aggregator: HealthAggregator, sse_bus) -> None:
    """Wire ``aggregator``'s publishes onto the SSE ``health`` channel.

    Registers one aggregator observer that forwards every report to
    :func:`publish_updated`. Call once per aggregator (the lazily-built
    module-level aggregator in ``scheduler_service.get_health_aggregator``
    is the production caller).
    """

    def _on_report(report: HealthReport) -> None:
        publish_updated(report, sse_bus)

    aggregator.add_observer(_on_report)
