#!/usr/bin/env python3
"""The migrations package: core mechanism + per-store schema modules.

Layout
------

* :mod:`ralphman.migrations.core` — the core migration mechanism
  (``Migration``, ``migration``, ``Schema``, ``SchemaRegistry``,
  ``register``/``get_schema``). This was ``ralphman/migrations.py``
  before the package refactor; its full design notes live in its module
  docstring.
* :mod:`ralphman.migrations.helpers` — the schema-change helpers
  (``add_column``, ``drop_column``, ``rename_table``, ``rename_column``,
  ``create_index``, ``rebuild_table``) and ``connect``. ``core`` and
  ``helpers`` were split out of the former ``registry.py`` monolith.
* :mod:`ralphman.migrations.chat_migrations` — the ``"chats"`` and
  ``"chat-messages"`` schemas (the chat view).
* :mod:`ralphman.migrations.board_migrations` — the ``"board"`` and
  ``"goal"`` schemas (the Kanban board and per-card goal databases).
  ``board_migrations`` itself is a thin re-export module; its DDL lives
  in three sibling modules split out of it:
  :mod:`ralphman.migrations.board_core_migrations` (board migrations
  1–8: the cards catalogue, history, search, tags, links, comments,
  and loop_config tables),
  :mod:`ralphman.migrations.board_drop_migrations` (board migration 22:
  dropping the ``loop_config`` table after the loop prompt collapsed
  to the ``loopPrompt`` setting),
  :mod:`ralphman.migrations.board_schema_migrations` (board migrations
  9–13: features, the pipeline tables, the durable event queue, and
  watch subscriptions — and the ``BOARD_SCHEMA`` definition), and
  :mod:`ralphman.migrations.goal_migrations` (the ``"goal"`` schema —
  the per-card goal database — and the ``GOAL_SCHEMA`` definition).
* :mod:`ralphman.migrations.registry_migrations` — the
  ``"workspace-registry"`` schema (the control plane's workspace
  registry database).

Import surface
--------------

This package re-exports the public API of ``core`` and ``helpers`` so
existing importers keep working unchanged::

    from ralphman import migrations

    @migrations.migration(1, "create catalogue table")
    def _create_catalogue(conn):
        ...

    schema = migrations.Schema("chats", [_create_catalogue])
    migrations.register(schema)

Importing this package also imports the schema modules, so all schemas
are registered in the default registry as soon as anything does
``from ralphman import migrations``.
"""

from __future__ import annotations

from . import core, helpers

# ``registry`` was the name of the pre-split monolith module; keep it
# importable (``from ralphman.migrations import registry``) as an alias
# for the core mechanism module. ``core`` re-exports ``connect`` from
# ``helpers``, so the alias exposes the full former public surface.
registry = core

from .core import (
    DEFAULT_TIMEOUT,
    AheadOfCodeError,
    Migration,
    MigrationError,
    MigrationFailure,
    Schema,
    SchemaRegistry,
    get_schema,
    register,
    migration,
    registry as default_registry,
)
from .helpers import (
    add_column,
    connect,
    create_index,
    drop_column,
    rebuild_table,
    rename_column,
    rename_table,
)

# Importing the schema modules registers their schemas in the default
# registry (registration happens at import time). The board DDL modules
# are imported first so ``board_migrations`` (below) can re-export them;
# each registers its schema at import time.
from . import board_core_migrations, board_schema_migrations, goal_migrations
from . import board_migrations, chat_migrations

# The control plane's workspace registry schema (the ``"workspace-registry"
# schema) registers itself at import.
from . import registry_migrations  # noqa: F401  (registers its schema)

__all__ = [
    "DEFAULT_TIMEOUT",
    "AheadOfCodeError",
    "Migration",
    "MigrationError",
    "MigrationFailure",
    "Schema",
    "SchemaRegistry",
    "add_column",
    "board_migrations",
    "chat_migrations",
    "connect",
    "core",
    "create_index",
    "default_registry",
    "drop_column",
    "get_schema",
    "helpers",
    "migration",
    "rebuild_table",
    "register",
    "registry",
    "rename_column",
    "rename_table",
]
