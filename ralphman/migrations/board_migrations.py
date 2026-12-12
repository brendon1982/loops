#!/usr/bin/env python3
"""Compatibility facade for the board/goal schema migration modules.

The DDL for the ``"board"`` and ``"goal"`` schemas used to live in this
module; it was split into three focused sibling modules (no file over
500 lines):

* :mod:`ralphman.migrations.board_core_migrations` — board migrations
  1–8: the ``cards`` catalogue, ``card_history``, the ``card_search``
  FTS5 index, ``tags`` / ``card_tags``, ``card_links``,
  ``card_comments``, and ``loop_config``;
* :mod:`ralphman.migrations.board_schema_migrations` — board migrations
  9–14: ``features``, ``cards.feature_id``, the review pipeline tables,
  the durable event queue (``events_log`` / ``event_cursors``),
  ``watch_subscriptions``, and the goal-85 event-queue additions
  (``events_log.type``, ``dead_letter``); also defines ``BOARD_SCHEMA``;
* :mod:`ralphman.migrations.goal_migrations` — the ``"goal"`` schema
  (the per-card goal database: ``goal``, ``iterations``, ``events``,
  ``exported``, ``progress``); also defines ``GOAL_SCHEMA``.

This module re-exports the full former public surface (``migrations``,
``BOARD_SCHEMA``, ``GOAL_SCHEMA``) so existing importers keep working
unchanged::

    from ralphman.migrations import board_migrations
    board_migrations.BOARD_SCHEMA.migrate(conn)

The schemas are registered in the default registry when the sibling
modules are imported (the package ``__init__`` imports them, and the
re-exports below do too), so importing this module alone still
registers both schemas. The design notes for the schema live in the
sibling modules' docstrings.
"""

from __future__ import annotations

try:
    from . import core as migrations
except ImportError:  # loaded as a bare top-level module (ralphman/ on sys.path)
    import core as migrations

try:
    from . import board_core_migrations, board_schema_migrations, goal_migrations
except ImportError:  # loaded as a bare top-level module (ralphman/ on sys.path)
    import board_core_migrations  # noqa: F401  (registers board 1-8)
    import board_schema_migrations  # noqa: F401  (registers board 9-14)
    import goal_migrations  # noqa: F401  (registers the goal schema)

#: The board catalogue database schema (``data/board.db``), defined in
#: :mod:`ralphman.migrations.board_schema_migrations`.
BOARD_SCHEMA = board_schema_migrations.BOARD_SCHEMA

#: The per-card goal database schema (``data/goals/goal-<id>.db``),
#: defined in :mod:`ralphman.migrations.goal_migrations`.
GOAL_SCHEMA = goal_migrations.GOAL_SCHEMA

__all__ = [
    "BOARD_SCHEMA",
    "GOAL_SCHEMA",
    "board_core_migrations",
    "board_schema_migrations",
    "goal_migrations",
    "migrations",
]
