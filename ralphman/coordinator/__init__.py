#!/usr/bin/env python3
"""The feature coordinator package: drives the feature lifecycle (goal 14).

The former single-module ``ralphman/coordinator.py`` was split into
focused submodules (no file exceeds ~500 lines):

* :mod:`ralphman.coordinator.constants` — the shared constants
  (``REFRESH_INTERVAL``, ``STOP_GRACE_TIMEOUT``, ``RECOVERY_ERROR``,
  ``PIPELINE_INTERRUPTED_EVENT``, ``GOAL_TEXT_TEMPLATE``);
* :mod:`ralphman.coordinator.defaults` — the production defaults for
  the coordinator's injectable seams (agent runner, workspace,
  settings provider, pipeline resolution, round cap, loop settings,
  tool registries);
* :mod:`ralphman.coordinator.publishing` — the best-effort durable/SSE
  publish helpers (pipeline events, the ``feature.reviewable``
  handoff, the ``pipeline.interrupted`` recovery event);
* :mod:`ralphman.coordinator.core` — the :class:`Coordinator` class
  itself (lifecycle, crash recovery, scheduler hooks, eligibility,
  feature status transitions, pipeline execution, materialization).

This ``__init__`` re-exports the public API so every existing
``from ralphman import coordinator`` / ``import coordinator`` consumer
keeps working unchanged. The full design documentation lives in the
:mod:`ralphman.coordinator.core` module docstring.
"""

from __future__ import annotations

try:
    from ralphman import events_log
except ImportError:  # running with ralphman/ itself on sys.path (server)
    import events_log

from .constants import (
    GOAL_TEXT_TEMPLATE,
    PIPELINE_INTERRUPTED_EVENT,
    RECOVERY_ERROR,
    REFRESH_INTERVAL,
    STOP_GRACE_TIMEOUT,
)
from .core import Coordinator

__all__ = [
    "Coordinator",
    "GOAL_TEXT_TEMPLATE",
    "PIPELINE_INTERRUPTED_EVENT",
    "RECOVERY_ERROR",
    "REFRESH_INTERVAL",
    "STOP_GRACE_TIMEOUT",
    "events_log",
]