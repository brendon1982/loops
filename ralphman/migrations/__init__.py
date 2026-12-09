#!/usr/bin/env python3
"""The migrations package: core mechanism + per-store schema modules.

Layout
------

* :mod:`ralphman.migrations.registry` — the core migration mechanism
  (``Migration``, ``migration``, ``Schema``, ``SchemaRegistry``,
  ``register``/``get_schema``, ``connect``, and the schema-change
  helpers). This was ``ralphman/migrations.py`` before the package
  refactor; its full design notes live in its module docstring.
* :mod:`ralphman.migrations.chat_migrations` — the ``"chats"`` and
  ``"chat-messages"`` schemas (the chat view).
* :mod:`ralphman.migrations.board_migrations` — the ``"board"`` and
  ``"goal"`` schemas (the Kanban board and per-card goal databases).

Import surface
--------------

This package re-exports the public API of ``registry`` so existing
importers keep working unchanged::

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

from . import registry
from .registry import (
    DEFAULT_TIMEOUT,
    AheadOfCodeError,
    Migration,
    MigrationError,
    MigrationFailure,
    Schema,
    SchemaRegistry,
    add_column,
    connect,
    create_index,
    drop_column,
    get_schema,
    rebuild_table,
    register,
    rename_column,
    rename_table,
    migration,
    registry as default_registry,
)

# Importing the schema modules registers their schemas in the default
# registry (registration happens at import time).
from . import board_migrations, chat_migrations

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
    "create_index",
    "default_registry",
    "drop_column",
    "get_schema",
    "rebuild_table",
    "register",
    "registry",
    "rename_column",
    "rename_table",
    "migration",
]
