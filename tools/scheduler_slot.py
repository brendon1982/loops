"""Canonical resolver for the in-server scheduler slot on ``paths``.

The scheduler slot is written by the scheduler service, which imports
the slot module under the bare name (``import paths`` — the server
puts ``ralphman/`` itself on ``sys.path``). The board tools must read
the SAME module object: ``from ralphman import paths`` can fork a
second module whose ``scheduler`` attribute stays ``None`` forever
even while the server's scheduler is alive, which made the stop
tools refuse with "Scheduler is not running." while a loop was
running. This mirrors the ``events_log`` twin-resolution pattern in
``tools/core/dispatch.py``: prefer whichever module object the
service side has already loaded, then fall back to either import
style, then to ``None`` (standalone workspace — the guards then
report "Scheduler is not running.").
"""

from __future__ import annotations

import sys


def resolve_scheduler():
    """Return the in-server scheduler, or ``None`` when none exists.

    Reading the slot never constructs a scheduler. The import is
    defensive: a missing/broken ``paths`` module degrades to ``None``.
    """
    canonical = sys.modules.get("paths") or sys.modules.get(
        "ralphman.paths")
    if canonical is None:
        try:
            import paths  # bare name: the module the service writes
            canonical = paths
        except ImportError:
            try:
                from ralphman import paths as canonical  # noqa: F811
            except ImportError:
                return None
    try:
        return canonical.scheduler
    except Exception:  # noqa: BLE001 — degrade to "no scheduler"
        return None
