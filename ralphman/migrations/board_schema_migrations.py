#!/usr/bin/env python3
"""Versioned schema migrations for the Kanban board storage databases.

All DDL for the board databases lives here, as migrations registered in
the :mod:`migrations` registry:

* ``"board"`` — the board catalogue database (``data/board.db``): the
  ``cards`` table (the Kanban catalogue), the ``features`` table (the
  feature-level work entities), the append-only ``card_history``
  movement log (also carrying feature status rows), the ``card_search``
  FTS5 index over card text, goal text, and feature text, the
  ``tags`` / ``card_tags`` card-tagging tables, the ``card_links``
  relations table, the ``card_comments`` annotation table, the
  single-row ``loop_config`` table (created by migration 8, dropped
  by migration 22 after the loop prompt collapsed to the ``loopPrompt``
  setting), the retired review pipeline tables
  (``pipeline_runs``, ``pipeline_steps``, ``pipeline_events``,
  ``goal_proposals`` — created by migration 11, dropped by
  migration 23), the durable event queue tables (``events_log``,
  ``event_cursors``), the ``watch_subscriptions`` table, the
  ``events_log.type`` column plus the ``dead_letter`` table, and the
  ``feature_links`` relations table (the feature-level counterpart of
  ``card_links``, migration 24);
* ``"goal"`` — the per-card goal database (``data/goals/goal-<id>.db``):
  the goal text, loop iterations, the event stream, and the exporter
  high-water mark.

The DDL is split across sibling modules (no file over 500 lines):

* :mod:`ralphman.migrations.board_core_migrations` — board migrations
  1-8 (the cards catalogue, history, search, tags, links, comments,
  and loop_config tables) plus board migration 25 (retiring the
  ``blocks`` link kind from ``card_links``);
* :mod:`ralphman.migrations.board_late_migrations` — board migrations
  9-20 (features, the pipeline tables, the durable event queue, watch
  subscriptions, the feature-parent invariant backstop/backfill, and
  the stale ``loop_config`` prompt refresh);
* :mod:`ralphman.migrations.board_feature_migrations` — the later
  feature-level changes (board migration 21: the feature worktree
  columns ``branch`` / ``base_sha``; board migration 24: the
  ``feature_links`` relations table; board migration 26: retiring the
  ``blocks`` link kind from ``feature_links``; board migration 27:
  extending the ``features.status`` CHECK with ``archived``; board
  migration 29: retiring the ``attention`` feature status);
* :mod:`ralphman.migrations.board_drop_migrations` — the table drops
  (board migration 22: dropping the ``loop_config`` table after the
  loop prompt collapsed to the ``loopPrompt`` setting; board migration
  23: dropping the retired review-pipeline tables).

This module combines both halves into the ``BOARD_SCHEMA`` list and
re-exports the late module's public names (``UNFILED_FEATURE_TITLE``
and the migration functions) so existing importers keep working.

Conventions
-----------

* Never edit a shipped migration: a schema change is a new migration
  appended to the owning sibling module (bump the version, add the
  function, add it to the schema's list below).
* Migration bodies use ``CREATE TABLE IF NOT EXISTS`` so that databases
  created by older bootstrap code (which left ``user_version`` at 0) are
  stamped by migration 0001 with no schema change — for databases whose
  schema already matches, the migration is a no-op schema-wise.
* Fresh databases run all migrations from 0; there is no separate schema
  snapshot.

Design notes
------------

* ``card_history.card_id`` is deliberately NOT a foreign key: cards can
  be deleted, and the history rows must survive deletion (the log is
  append-only and outlives the cards it describes).
* ``cards.position`` is REAL so reordering within a column is a cheap
  midpoint insert without renumbering the whole column.
* The ``goal`` table is a single-row table (``id = 1``) holding the goal
  text in three columns (``title``, ``body``, ``prompt``). A single-row
  design keeps reads/writes trivial and leaves room for a distinct
  prompt override without a key/value indirection.
* ``exported`` is a single-row table (``id = 1``) with a ``last_seq``
  high-water mark, making the log exporter idempotent and restart-safe.
* ``card_tags.card_id`` is deliberately NOT a foreign key: when a
  card is deleted its ``card_tags`` rows are removed explicitly by
  :class:`ralphman.board.BoardStore` (``delete_card``), and orphan tag
  names may remain in ``tags`` (a tag name is cheap to recreate on
  demand, so no cascade cleanup is attempted).
* ``card_links.from_id`` / ``card_links.to_id`` are deliberately NOT
  foreign keys either (the log-style tables in this schema outlive
  cards): when a card is deleted its link rows are removed explicitly
  by :class:`ralphman.board.BoardStore` (``delete_card``), and a link
  whose target card no longer exists simply resolves to ``(deleted)``.
* ``card_comments.card_id`` is deliberately NOT a foreign key: when a
  card is deleted its comment rows are removed explicitly by
  :class:`ralphman.board.BoardStore` (``delete_card``) — comments
  travel with the card and do not outlive it.
* ``card_search`` is an FTS5 virtual table indexing card ``title`` /
  ``description``, the goal ``title`` / ``body`` of each card's goal
  database, and feature ``title`` / ``description``. FTS5 lives in one
  database while goal text lives in per-card databases, so the index is
  a single FTS table in the board database with columns
  ``(card_id, source, text)`` where ``source`` is ``card``, ``goal``,
  or ``feature`` (feature rows carry the feature id in ``card_id``).
  Triggers cannot reach across databases, so the table is kept in sync
  by explicit rebuild/refresh calls from
  :class:`ralphman.board.BoardStore` (``rebuild_search_index`` and the
  per-card / per-feature index hooks), not by DDL here.

The design notes for the feature/pipeline/event-queue/watch tables
(migrations 9-20) live in
:mod:`ralphman.migrations.board_late_migrations`, and the design note
for the ``features`` worktree columns (migration 21) lives in
:mod:`ralphman.migrations.board_feature_migrations`.
"""

from __future__ import annotations

try:
    from . import core as migrations
except ImportError:  # loaded as a bare top-level module (ralphman/ on sys.path)
    import core as migrations

# The early board migrations (1-8) live in the sibling module; importing
# it here keeps the ``BOARD_SCHEMA`` list below complete in this module.
try:
    from . import board_core_migrations as _board_core
    from .board_core_migrations import _retire_blocks_card_links
except ImportError:  # loaded as a bare top-level module (ralphman/ on sys.path)
    import board_core_migrations as _board_core  # noqa: F401
    from board_core_migrations import _retire_blocks_card_links  # noqa: F401

# The later board migrations (9-20) live in the sibling module (extracted
# when this module grew past the repo's 500-line limit); importing it
# here keeps the ``BOARD_SCHEMA`` list complete and re-exports its
# public names so existing importers keep working.
try:
    from . import board_feature_migrations as _board_feature
    from .board_feature_migrations import (
        _add_archived_feature_status,
        _add_feature_worktree_columns,
        _add_history_detail_column,
        _create_feature_links_table,
        _retire_attention_feature_status,
        _retire_blocks_feature_links,
    )
except ImportError:  # loaded as a bare top-level module (ralphman/ on sys.path)
    import board_feature_migrations as _board_feature  # noqa: F401
    from board_feature_migrations import (  # noqa: F401  (re-export)
        _add_archived_feature_status,
        _add_feature_worktree_columns,
        _add_history_detail_column,
        _create_feature_links_table,
        _retire_attention_feature_status,
        _retire_blocks_feature_links,
    )

# The table-drop migrations live in their own sibling module; importing
# it here keeps the ``BOARD_SCHEMA`` list below complete.
try:
    from . import board_drop_migrations as _board_drop
except ImportError:  # loaded as a bare top-level module (ralphman/ on sys.path)
    import board_drop_migrations as _board_drop  # noqa: F401

try:
    from . import board_late_migrations as _board_late
    from .board_late_migrations import (  # noqa: F401  (re-export)
        UNFILED_FEATURE_TITLE,
        _add_cancelled_status,
        _add_cards_feature_id,
        _add_comment_send_to_loop,
        _add_event_type_and_dead_letter,
        _add_watch_delivery_columns,
        _backfill_parentless_cards,
        _create_event_queue_tables,
        _create_features_table,
        _create_pipeline_tables,
        _create_watch_subscriptions_table,
        _refresh_stale_loop_prompt,
        _reject_parentless_card_inserts,
    )
except ImportError:  # loaded as a bare top-level module (ralphman/ on sys.path)
    import board_late_migrations as _board_late  # noqa: F401
    from board_late_migrations import (  # noqa: F401  (re-export)
        UNFILED_FEATURE_TITLE,
        _add_cancelled_status,
        _add_cards_feature_id,
        _add_comment_send_to_loop,
        _add_event_type_and_dead_letter,
        _add_watch_delivery_columns,
        _backfill_parentless_cards,
        _create_event_queue_tables,
        _create_features_table,
        _create_pipeline_tables,
        _create_watch_subscriptions_table,
        _refresh_stale_loop_prompt,
        _reject_parentless_card_inserts,
    )


#: The board catalogue database schema (``data/board.db``).
BOARD_SCHEMA = migrations.Schema("board", [
    _board_core._create_cards_table,
    _board_core._create_card_history_table,
    _board_core._index_card_history,
    _board_core._create_card_search_table,
    _board_core._create_tags_tables,
    _board_core._create_card_links_table,
    _board_core._create_card_comments_table,
    _board_core._create_loop_config_table,
    _create_features_table,
    _add_cards_feature_id,
    _create_pipeline_tables,
    _create_event_queue_tables,
    _create_watch_subscriptions_table,
    _add_event_type_and_dead_letter,
    _add_cancelled_status,
    _add_watch_delivery_columns,
    _add_comment_send_to_loop,
    _reject_parentless_card_inserts,
    _backfill_parentless_cards,
    _refresh_stale_loop_prompt,
    _board_feature._add_feature_worktree_columns,
    _board_drop._drop_loop_config_table,
    _board_drop._drop_pipeline_tables,
    _board_feature._create_feature_links_table,
    _retire_blocks_card_links,
    _retire_blocks_feature_links,
    _add_archived_feature_status,
    _add_history_detail_column,
    _retire_attention_feature_status,
])

migrations.register(BOARD_SCHEMA)
