#!/usr/bin/env python3
"""Retention, topic, and channel constants for the durable event queue.

See the :mod:`events_log` package docstring for the topic taxonomy and
the retention policy these constants encode.
"""

from __future__ import annotations

#: Retention: rows older than this many days are pruned.
RETENTION_DAYS = 7

#: Retention: at most this many rows are kept (the newest survive).
MAX_ROWS = 100_000

#: Internal topics for state transitions the watch machinery needs.
GOAL_TRANSITION_TOPIC = "goal.transition"
FEATURE_TRANSITION_TOPIC = "feature.transition"
PIPELINE_FINISHED_TOPIC = "pipeline.finished"

#: The scheduler-to-coordinator handoff topic (goal 32): published when
#: a feature's rollup condition is met (all cards done, feature
#: ``running -> reviewing``). The pipeline consumer thread reads it and
#: runs the review pipeline off the scheduler thread.
FEATURE_REVIEWABLE_TOPIC = "feature.reviewable"

#: The chat-classification handoff topic (goal 34): the turn worker
#: publishes it after a chat's first turn completes (cheap guards only,
#: no claim); the chat consumer thread reads it, claims the chat with
#: ``claim_classification`` and runs the one-shot title call with
#: bounded retries. Durable, so a restart mid-classification retries
#: instead of leaving the chat unclassified forever.
CHAT_CLASSIFY_TOPIC = "chat.classify"

#: The board channel name (kept in sync with board_api.BOARD_CHANNEL).
BOARD_CHANNEL = "board"

#: The feature pipeline channel prefix (board_api.FEATURE_CHANNEL_PREFIX).
FEATURE_CHANNEL_PREFIX = "feature-"

#: How often (at most) a publish triggers a prune sweep, in seconds.
PRUNE_INTERVAL_SECONDS = 300.0
