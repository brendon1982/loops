#!/usr/bin/env python3
"""Read-only HTTP endpoint for the health snapshot.

Serves ``GET /api/health``: the health aggregator's in-memory snapshot
(per-subsystem status, ``published_at``, arbitrary ``data`` payload,
staleness flags, and the aggregate verdict).

Design constraint: this module reads *only* the aggregator's
in-memory state (via ``paths.health_aggregator``). It must never
import or call into individual subsystems — subsystems push their
health onto the bus, the aggregator remembers it, and the endpoint
just serialises the snapshot. When no aggregator exists yet (no
publisher has run), the endpoint degrades gracefully with an empty
snapshot instead of failing.
"""

from __future__ import annotations

import logging

import ralphman.paths as paths

logger = logging.getLogger("ralphman.health_api")


def handle_health_get(handler, path: str, parsed) -> None:
    """Route ``GET /api/health`` — the aggregator's snapshot."""
    if path != "/api/health":
        return handler._send_error_json("Not found", 404)
    aggregator = paths.health_aggregator
    if aggregator is None:
        # No aggregator built yet (no publisher has run): an empty
        # snapshot is the honest answer, not an error.
        return handler._send_json({
            "status": "healthy",
            "generated_at": None,
            "subsystems": {},
        })
    return handler._send_json(aggregator.snapshot())
