"""The health report model.

A :class:`HealthReport` is the single payload type flowing through the
health bus. It carries the subsystem name, a status string, the
publish timestamp, and an *arbitrary* informational ``data`` dict —
the bus never interprets or constrains that dict, so any publisher can
attach whatever it likes (last message id, cursor, lag, counts, ...).

Status is intentionally not an enum: known values are
``healthy`` / ``degraded`` / ``wedged``, but an unknown status is
preserved verbatim rather than rejected, so a publisher can surface a
new condition without a coordinated model change.
"""

from dataclasses import dataclass, field
from typing import Any, Dict


#: Status values the aggregator and UI know about. The model does not
#: enforce this set — unknown statuses pass through untouched.
STATUS_HEALTHY = "healthy"
STATUS_DEGRADED = "degraded"
STATUS_WEDGED = "wedged"


@dataclass
class HealthReport:
    """One subsystem's health snapshot at a point in time.

    Attributes:
        subsystem: The publishing subsystem's name (e.g.
            ``"chat-consumer"``).
        status: ``healthy`` / ``degraded`` / ``wedged`` — or any other
            string; unknown values are surfaced, not rejected.
        published_at: Unix timestamp (seconds, float) of the publish.
        data: Arbitrary informational payload. The bus treats this as
            opaque; consumers decide what to display or act on.
    """

    subsystem: str
    status: str
    published_at: float
    data: Dict[str, Any] = field(default_factory=dict)
