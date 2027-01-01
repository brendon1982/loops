#!/usr/bin/env python3
"""The single server-side UTC timestamp formatter.

Every server-side rendering of a stored unix timestamp as
``YYYY-MM-DD HH:MM:SS`` UTC text goes through here. The module lives
in ``shared/`` because two consumer trees need it -- ``ralphman``
(server) and ``tools`` (chat tools) -- and the dependency direction
between those trees is one-way: neither may import the other, so
``shared`` is the only home both can reach without inverting a
cross-tree dependency (same rationale as :mod:`shared.duration`).

Semantics (pure, never raises):

* ``None`` renders as ``""`` (the caller omits the line, not the
  stamp).
* An unparseable value renders as ``str(value)`` -- never an
  exception, never a partial stamp.
* Parsing accepts anything ``float()`` accepts; rendering uses
  ``time.gmtime`` so output is always UTC regardless of the local
  timezone.
"""

from __future__ import annotations

import time

#: The canonical timestamp pattern: UTC, seconds precision.
TIMESTAMP_PATTERN = "%Y-%m-%d %H:%M:%S"


def parse_utc(value):
    """Parse a unix timestamp into a UTC ``struct_time``, or ``None``.

    The single parse seam for the tree: returns ``None`` for
    ``None`` and for any value ``float()``/``time.gmtime`` cannot
    handle. ``shared.duration`` builds its own stamp forms on this so
    both modules agree on what is parseable.
    """
    if value is None:
        return None
    try:
        return time.gmtime(float(value))
    except (TypeError, ValueError, OSError, OverflowError):
        return None


def format_utc(value) -> str:
    """Format a unix timestamp as UTC text (empty when absent).

    Returns ``""`` for ``None``; unparseable values fall back to
    ``str(value)``.
    """
    gt = parse_utc(value)
    if gt is None:
        return "" if value is None else str(value)
    try:
        return time.strftime(TIMESTAMP_PATTERN, gt)
    except (ValueError, OSError):
        return str(value)
