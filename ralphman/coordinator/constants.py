#!/usr/bin/env python3
"""Shared constants for the feature coordinator package.

Kept in one place so every coordinator submodule (and the package
``__init__`` re-export surface) resolves the same values.
"""

from __future__ import annotations

#: How long the coordinator's housekeeping thread sleeps between
#: attention-flag refreshes.
REFRESH_INTERVAL = 2.0

#: Bounded drain grace period (seconds, goal 35): the housekeeping
#: thread checks the stop event between sweeps, so a well-behaved
#: thread exits within one refresh interval. A thread still alive after
#: the grace period is abandoned (logged) instead of blocking shutdown
#: forever.
STOP_GRACE_TIMEOUT = 5.0

#: Error text used by :meth:`Coordinator.recover` for stale runs.
RECOVERY_ERROR = "pipeline run died with server shutdown"

#: The durable event type published for every stale run recovered at
#: startup (goal 33, Option A): the UI/agent sees what happened and a
#: re-run is one action away. The round is never auto-re-queued.
PIPELINE_INTERRUPTED_EVENT = "pipeline.interrupted"

#: The goal text template for materialized proposals.
GOAL_TEXT_TEMPLATE = "{title}\n\n{body}\n\nRationale: {rationale}"