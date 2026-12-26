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

#: The durable iteration-finished topic: the scheduler's loop runner
#: publishes it on every loop-iteration finish (every status, including
#: the terminal ones), so the watch dispatcher can fire
#: ``iteration_completed`` subscriptions on the edge the event carries.
GOAL_ITERATION_TOPIC = "goal.iteration"

#: The chat-classification handoff topic: the turn worker
#: publishes it after a chat's first turn completes (cheap guards only,
#: no claim); the chat consumer thread reads it, claims the chat with
#: ``claim_classification`` and runs the one-shot title call with
#: bounded retries. Durable, so a restart mid-classification retries
#: instead of leaving the chat unclassified forever.
CHAT_CLASSIFY_TOPIC = "chat.classify"

#: The subagent-job handoff topic: producers (the subagent tool, when
#: the sibling goal wires it) publish ``subagent.job`` rows carrying a
#: run id; the dedicated subagent worker thread reads that topic and
#: runs each brief sequentially. Dedicated on purpose — a subagent run
#: shares no queue with the board goal loops or the chat classifier, so
#: a long brief never blocks those consumers.
SUBAGENT_JOB_TOPIC = "subagent.job"

#: The board channel name (kept in sync with board_api.BOARD_CHANNEL).
BOARD_CHANNEL = "board"

#: The per-feature channel prefix (board_api.FEATURE_CHANNEL_PREFIX).
FEATURE_CHANNEL_PREFIX = "feature-"

#: The SSE channel name for the events screen's live notify signals.
#: The durable log itself publishes a lightweight notify (which list
#: changed) on this channel after a queue row or a dead-letter row is
#: committed; the client refetches from the paged endpoints (the server
#: stays authoritative — the queue can hold a lot of data, so the row
#: never rides the SSE frame).
EVENTS_CHANNEL = "events"

#: Notify event types published on :data:`EVENTS_CHANNEL`: the queue
#: list gained a durable log row, or a row was parked in the
#: dead-letter store.
QUEUE_EVENT = "queue_event"
DEAD_LETTER_EVENT = "dead_letter_event"

#: How often (at most) a publish triggers a prune sweep, in seconds.
PRUNE_INTERVAL_SECONDS = 300.0
