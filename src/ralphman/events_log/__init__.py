#!/usr/bin/env python3
"""Durable event queue: a SQLite-backed producer-consumer log.

The in-memory :mod:`events` bus is a UI transport (SSE fan-out); this
package adds the durable signal channel the watch machinery,
the chat-consumer handoff, and replay-based recovery
need: "this transition just happened, here is the payload",
delivered at-least-once and surviving restarts.

Storage
-------

Three tables in the board database (``data/board.db``, migrations 12
and 14 of the ``board`` schema):

* ``events_log`` — the append-only log: autoincrement ``seq`` (primary
  key, the global ordering), ``channel`` (the topic name), ``type``
  (the event type — message parity; ``NULL`` on rows written
  before migration 14, whose readers fall back to ``payload["type"]``),
  ``payload`` (JSON text), ``created`` (REAL, indexed for age-based
  pruning).
* ``event_cursors`` — one row per consumer name with a ``last_seq``
  high-water mark.
* ``dead_letter`` — the rows a consumer failed to handle past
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
  ``card_stop_requested``, ``card_force_progress_requested``,
  ``feature_created``, ``feature_moved``,
  ``feature_updated``, ``feature_deleted``, ``feature_stop_requested``,
  ``scheduler_status``, ``coordinator_status``). The ``type`` field of
  the payload names the specific event.
* ``feature-<id>`` — one feature's channel events (the per-feature
  scoped events the feature views produce).
* ``goal.transition`` / ``feature.transition`` — internal topics for
  state transitions the watch machinery needs. Producers
  publish them through :func:`publish_transition`; nothing emits them
  yet beyond the retrofit sites' natural equivalents.
* ``goal.iteration`` — one loop iteration finished (every status):
  the scheduler's loop runner publishes it so ``iteration_completed``
  watch subscriptions fire on the edge the event carries.
* ``chat.classify`` — the turn-worker-to-chat-consumer handoff: the
  chat consumer thread reads it and runs the one-shot classification
  with bounded retries.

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
* :mod:`events_log.views` — the events view's read-only queries and
  the ``events``-channel live-notify helpers.
* :mod:`events_log.default` — the process-wide default log and the
  module-level :func:`publish` / :func:`read_events` / :func:`ack`
  helpers.
* :mod:`events_log.contract` — the message contract: the
  payload shapes, the producer constructors, and the consumer-side
  decoder, re-exported here.

Usage::

    from ralphman import events_log

    seq = events_log.publish("board", "card_moved", {"card": card})
    for row in events_log.read_events("consumer-a"):
        ...
    events_log.ack("consumer-a", row["seq"])
"""

from __future__ import annotations

from .constants import (
    BOARD_CHANNEL,
    CHAT_CLASSIFY_TOPIC,
    DEAD_LETTER_EVENT,
    EVENTS_CHANNEL,
    FEATURE_CHANNEL_PREFIX,
    FEATURE_TRANSITION_TOPIC,
    GOAL_ITERATION_TOPIC,
    GOAL_TRANSITION_TOPIC,
    MAX_ROWS,
    PRUNE_INTERVAL_SECONDS,
    QUEUE_EVENT,
    RETENTION_DAYS,
    SUBAGENT_JOB_TOPIC,
)
from .contract import (
    ContractError,
    board_event_type,
    decode_board_card_id,
    decode_board_feature_id,
    decode_chat_classify,
    decode_subagent_job,
    decode_event,
    decode_goal_iteration,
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
    make_feature_transition,
    make_goal_iteration,
    make_goal_transition,
    make_subagent_job,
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
    "GOAL_ITERATION_TOPIC",
    "CHAT_CLASSIFY_TOPIC",
    "SUBAGENT_JOB_TOPIC",
    "BOARD_CHANNEL",
    "FEATURE_CHANNEL_PREFIX",
    "PRUNE_INTERVAL_SECONDS",
    "EVENTS_CHANNEL",
    "QUEUE_EVENT",
    "DEAD_LETTER_EVENT",
    # The message contract: one shape, both sides.
    "ContractError",
    "decode_event",
    "decode_chat_classify",
    "decode_subagent_job",
    "decode_transition",
    "decode_goal_iteration",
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
    "make_subagent_job",
    "make_feature_event",
    "make_feature_id_event",
    "make_feature_transition",
    "make_goal_iteration",
    "make_goal_transition",
]
# --------------------------------------------------------------------------
# Bare-import alias (both roots are on sys.path: ``src/`` and ``src/ralphman/``).
# --------------------------------------------------------------------------
#
# ``ralphman.events_log`` and a bare ``import events_log`` are otherwise
# two distinct module objects, and each drags a *second copy* of the
# ``default`` submodule along with it (loaded once as
# ``ralphman.events_log.default``, once as ``events_log.default``), so
# the two identities have separate ``_default_log`` globals: a test
# setting the default log on one would miss the producer reaching the
# other. Alias the two package names to the same module object so
# ``_default_log`` and every re-exported name stay single per process,
# mirroring the ``events`` and ``migrations`` packages' aliasing.
import sys as _sys

_self = _sys.modules[__name__]
if _self.__name__ == "ralphman.events_log":
    # Loaded as ``ralphman.events_log``: alias the bare name to the same
    # object. ``setdefault`` so a bare ``events_log`` module already
    # loaded first is never replaced (the reverse direction aliases below).
    _sys.modules.setdefault("events_log", _self)
elif _self.__name__ == "events_log":
    # Loaded bare (``ralphman/`` on sys.path). The import machinery has
    # already registered ``ralphman.events_log`` in ``sys.modules``
    # before this module's code runs (the parent attribute import
    # happens first), so a plain ``not in`` guard can never fire; check
    # whether the registered entry is *this* module instead. It is not
    # (the parent import executed this same file under the qualified
    # name and stored that separate object), so replace it with the
    # bare module — every later ``from ralphman import events_log``
    # binds this object, keeping ``_default_log`` single.
    _sys.modules["ralphman.events_log"] = _self
    _pkg = _sys.modules.get("ralphman")
    if _pkg is not None and getattr(_pkg, "events_log", None) is not _self:
        _pkg.events_log = _self
