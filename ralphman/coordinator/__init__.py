#!/usr/bin/env python3
"""The feature coordinator package: drives the feature lifecycle.

The former single-module ``ralphman/coordinator.py`` was split into
focused submodules (no file exceeds ~500 lines):

* :mod:`ralphman.coordinator.constants` — the shared constants
  (``REFRESH_INTERVAL``, ``STOP_GRACE_TIMEOUT``);
* :mod:`ralphman.coordinator.defaults` — the production defaults for
  the coordinator's injectable seams (workspace, data dir, settings
  provider);
* :mod:`ralphman.coordinator.health` — the housekeeping-thread health
  publish helpers (per-pass heartbeat onto the health bus);
* :mod:`ralphman.coordinator.publish` — the board-channel/event-topic
  publish helpers for coordinator-driven feature transitions;
* :mod:`ralphman.coordinator.feature_state` — the scheduler hooks,
  attention refresh, eligibility/ordering, status transitions, and
  the startup stranded-status remap;
* :mod:`ralphman.coordinator.core` — the :class:`Coordinator` class
  itself (lifecycle and housekeeping thread).

This ``__init__`` re-exports the public API so every existing
``from ralphman import coordinator`` / ``import coordinator`` consumer
keeps working. The full design documentation lives in the
:mod:`ralphman.coordinator.core` module docstring.
"""

from __future__ import annotations

try:
    from ralphman import events_log
except ImportError:  # running with ralphman/ itself on sys.path (server)
    import events_log

from .constants import (
    REFRESH_INTERVAL,
    STOP_GRACE_TIMEOUT,
)
from .core import Coordinator
from .health import (
    publish_coordinator_heartbeat,
    coordinator_health_data,
)
from .worktree_hooks import WorktreeMixin

__all__ = [
    "REFRESH_INTERVAL",
    "STOP_GRACE_TIMEOUT",
    "Coordinator",
    "WorktreeMixin",
    "coordinator_health_data",
    "events_log",
    "publish_coordinator_heartbeat",
]
