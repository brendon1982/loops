#!/usr/bin/env python3
"""Durable event queue: a SQLite-backed producer-consumer log (goal 27).

The in-memory :mod:`events` bus is a UI transport (SSE fan-out); this
package adds the durable signal channel the watch machinery (goal 28+),
the scheduler-coordinator handoff (goal 32), and replay-based recovery
(goal 33) need: "this transition just happened, here is the payload",
delivered at-least-once and surviving restarts.

Storage
-------

Three tables in the board database (``data/board.db``, migrations 12
and 14 of the ``board`` schema):

* ``events_log`` — the append-only log: autoincrement ``seq`` (primary
  key, the global ordering), ``channel`` (the topic name), ``type``
  (the event type — goal 85 message parity; ``NULL`` on rows written
  before migration 14, whose readers fall back to ``payload["type"]``),
  ``payload`` (JSON text), ``created`` (REAL, indexed for age-based
  pruning).
* ``event_cursors`` — one row per consumer name with a ``last_seq``
  high-water mark.
* ``dead_letter`` (goal 85) — the rows a consumer failed to handle past
  the retry bound, parked here (keyed by ``(consumer, seq)``) so the
  consumer's cursor can advance past them.

Key decisions (documented per the goal)
---------------------------------------

* **Cursor model: per-consumer cursors.** A single global cursor would
  force every consumer to share one delivery position — the first
  consumer to advance it would blind the others. Per-consumer cursors
  (keyed by consumer name in ``event_cursors``) let independent
  consumers read the same events at their own pace; at-least-once
  delivery means a consumer that crashes before advancing its cursor
  simply re-reads the events it did not acknowledge.
* **Chat-channel events stay in-memory.** They are high-volume and
  UI-oriented; the UI already refetches full state from the API, so
  they never enter the durable log. Only the topics below are durable.
* **Pruning: age + row count, cursors reset — never stuck.** Rows
  older than ``RETENTION_DAYS`` days, and rows beyond the newest
  ``MAX_ROWS`` rows, are deleted. A consumer whose cursor falls behind
  the pruned window is *reset* to the oldest surviving ``seq`` (its
  cursor is clamped forward, never left pointing at deleted rows): the
  consumer misses the pruned history but keeps receiving everything
  from the reset point on. The log is a signal channel, not an archive.

Topic taxonomy
--------------

Durable topics (written to ``events_log`` by the retrofit sites in
:mod:`board_api`):

* ``board`` — board-scoped lifecycle events (``card_created``,
  ``card_updated``, ``card_deleted``, ``card_moved``,
  ``card_stop_requested``, ``feature_created``, ``feature_moved``,
  ``feature_updated``, ``feature_deleted``, ``feature_stop_requested``,
  ``scheduler_status``, ``coordinator_status``). The ``type`` field of
  the payload names the specific event.
* ``feature-<id>`` — one feature's pipeline events (``pipeline_event``,
  ``pipeline_run_started``, ``pipeline_run_finished``,
  ``pipeline_step_finished``, ``proposal_materialized``, ...).
* ``pipeline.finished`` — internal topic: emitted whenever a pipeline
  run finishes (the coordinator's ``pipeline_run_finished``), so the
  watch machinery can subscribe to "any pipeline finished" without
  knowing feature ids.
* ``goal.transition`` / ``feature.transition`` — internal topics for
  state transitions the watch machinery needs (goal 28+). Producers
  publish them through :func:`publish_transition`; nothing emits them
  yet beyond the retrofit sites' natural equivalents.
* ``feature.reviewable`` — the scheduler-to-coordinator handoff
  (goal 32): the coordinator's rollup hook publishes it when a
  feature's cards are all done (``running -> reviewing``); the
  pipeline consumer thread reads it and runs the review pipeline off
  the scheduler thread.
* ``pipeline.interrupted`` — crash recovery (goal 33): the
  coordinator's ``recover()`` publishes it for every stale ``running``
  pipeline run it fails at startup, so the UI/agent can see what
  happened and a re-run is one action away (the user still decides —
  the round is never auto-re-queued).

UI-only topics (in-memory bus only, never durable): the chat channels
(``<chat-id>`` with ``chat_updated`` / ``turn_error``) and the
``card-<id>`` goal-event channel (fed by the card poller from the
per-card goal databases).

Atomicity rule
--------------

A producer writes the durable row and the bus fan-out in one step:
:func:`publish` inserts the log row inside one transaction and only
then fans the event out on the in-memory bus, so a consumer never sees
a transition the log missed. If the row write fails, nothing is
published anywhere (the producer's own error handling decides whether
that is fatal).

Package layout
--------------

The former single module was split into focused submodules (no public
API change — everything below is re-exported here):

* :mod:`events_log.constants` — retention/topic/channel constants.
* :mod:`events_log.store` — the :class:`EventLog` class (producers,
  consumers, dead letter, retention) and the shared ``_suppress``
  helper.
* :mod:`events_log.default` — the process-wide default log and the
  module-level :func:`publish` / :func:`read_events` / :func:`ack`
  helpers.
* :mod:`events_log.contract` — the message contract (goal 91): the
  payload shapes, the producer constructors, and the consumer-side
  decoder, re-exported here.

Usage::

    import events

    seq = events.publish("board", "card_moved", {"card": card})
    for row in events.read_events("consumer-a"):
        ...
    events.ack("consumer-a", row["seq"])
"""

from __future__ import annotations

from .constants import (
    BOARD_CHANNEL,
    CHAT_CLASSIFY_TOPIC,
    FEATURE_CHANNEL_PREFIX,
    FEATURE_REVIEWABLE_TOPIC,
    FEATURE_TRANSITION_TOPIC,
    GOAL_TRANSITION_TOPIC,
    MAX_ROWS,
    PIPELINE_FINISHED_TOPIC,
    PRUNE_INTERVAL_SECONDS,
    RETENTION_DAYS,
)
from .contract import (
    ContractError,
    board_event_type,
    decode_board_card_id,
    decode_board_feature_id,
    decode_chat_classify,
    decode_event,
    decode_feature_reviewable,
    decode_transition,
    is_card_event,
    is_feature_event,
    make_board_mirror,
    make_card_event,
    make_card_id_event,
    make_card_moved,
    make_chat_classify,
    make_feature_event,
    make_feature_id_event,
    make_feature_reviewable,
    make_feature_transition,
    make_goal_transition,
    make_pipeline_finished,
    make_pipeline_interrupted,
)
from .default import (
    ack,
    get_default_log,
    publish,
    publish_transition,
    read_events,
    reset_lagging_cursors,
    set_default_log,
)
from .store import EventLog

__all__ = [
    "EventLog",
    "publish",
    "publish_transition",
    "read_events",
    "ack",
    "get_default_log",
    "set_default_log",
    "reset_lagging_cursors",
    "RETENTION_DAYS",
    "MAX_ROWS",
    "GOAL_TRANSITION_TOPIC",
    "FEATURE_TRANSITION_TOPIC",
    "PIPELINE_FINISHED_TOPIC",
    "FEATURE_REVIEWABLE_TOPIC",
    "CHAT_CLASSIFY_TOPIC",
    "BOARD_CHANNEL",
    "FEATURE_CHANNEL_PREFIX",
    "PRUNE_INTERVAL_SECONDS",
    # The message contract (goal 91): one shape, both sides.
    "ContractError",
    "decode_event",
    "decode_chat_classify",
    "decode_feature_reviewable",
    "decode_transition",
    "decode_board_card_id",
    "decode_board_feature_id",
    "board_event_type",
    "is_card_event",
    "is_feature_event",
    "make_board_mirror",
    "make_card_event",
    "make_card_id_event",
    "make_card_moved",
    "make_chat_classify",
    "make_feature_event",
    "make_feature_id_event",
    "make_feature_reviewable",
    "make_feature_transition",
    "make_goal_transition",
    "make_pipeline_finished",
    "make_pipeline_interrupted",
]
