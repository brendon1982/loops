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

Importing this package also imports the two schema modules, so all four
schemas are registered in the default registry as soon as anything does
``from ralphman import migrations`` (or the bare ``import migrations``
fallback below).

Bare-import fallback
--------------------

The server runs with ``ralphman/`` itself on ``sys.path``, so the old
``import migrations`` / ``import chat_migrations`` / ``import board_migrations``
style must keep working. When the package-style import fails, this module
loads the sibling modules from its own directory and registers them under
the bare names in ``sys.modules`` — the same module objects the package
aliases point at, so the schema registry stays single and identity
comparisons keep working.
"""

from __future__ import annotations

import sys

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
# schema) registers itself at import. It is imported from here rather than
# aliased under a bare name: the registry store imports it package-style,
# and there is no bare-import call site for it.
from . import registry_migrations  # noqa: F401  (registers its schema)

# --------------------------------------------------------------------------
# Bare-import fallback (server runs with ralphman/ itself on sys.path).
# --------------------------------------------------------------------------

_self = sys.modules[__name__]
if "migrations" not in sys.modules:
    # Alias this package under the bare name so ``import migrations``
    # (with ralphman/ on sys.path) resolves to the package itself. When
    # the package *is* the top-level ``migrations`` module (imported
    # bare), this is already itself and the alias is a no-op.
    sys.modules["migrations"] = _self
# Alias the schema modules under their bare names too, so a bare
# ``import chat_migrations`` / ``import board_migrations`` resolves to
# the same module objects the package attributes point at — one module,
# one schema registry. (The ``from . import ...`` above already ran
# them, so their schemas are registered in the default registry.)
for _bare in ("chat_migrations", "board_migrations"):
    if _bare not in sys.modules:
        sys.modules[_bare] = getattr(_self, _bare)
# ``core`` and ``helpers`` are the split successors of the former
# ``registry`` module. The server runs with ``ralphman/migrations/``
# itself on ``sys.path``, where a bare ``import core`` / ``import
# helpers`` would otherwise resolve to *different* module objects than
# the package submodules — two schema registries. Alias the bare names
# to the same module objects the package attributes point at, so the
# registry stays single and identity comparisons keep working.
for _bare in ("core", "helpers"):
    if _bare not in sys.modules:
        sys.modules[_bare] = getattr(_self, _bare)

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
