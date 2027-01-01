"""Canonical resolver for the in-server scheduler slot on ``paths``.

The scheduler slot is written by the scheduler service, which imports
the slot module package-qualified (``from ralphman import paths``).
The board tools must read the SAME module object: ``paths`` has a
module-level ``scheduler`` slot, and reading a second (forked) module
whose ``scheduler`` attribute stays ``None`` forever would make the
stop tools refuse with "Scheduler is not running." while a loop was
running. The resolver therefore prefers whichever module object has
already been loaded, then falls back to the package-qualified import,
then to ``None`` (standalone workspace — the guards then report
"Scheduler is not running.").
"""

from __future__ import annotations

import sys


def resolve_scheduler():
    """Return the in-server scheduler, or ``None`` when none exists.

    Reading the slot never constructs a scheduler. The import is
    defensive: a missing/broken ``paths`` module degrades to ``None``.
    """
    canonical = sys.modules.get("ralphman.paths")
    if canonical is None:
        try:
            from ralphman import paths as canonical
        except ImportError:
            return None
    try:
        return canonical.scheduler
    except Exception:  # noqa: BLE001 — degrade to "no scheduler"
        return None
