#!/usr/bin/env python3
"""The control plane's workspace registry: store package.

The registry is the control plane's one persistent surface — a record
of every workspace this machine knows about (name, workspace
directory, data location, optional worktree root, port). The control
plane deliberately owns NO board/chat/goal data; those stay in each
workspace's own server (see the multi-workspace plan's settled
topology decision).

The package re-exports the store's public API so callers can use
either spelling::

    from ralphman import registry
    registry.RegistryStore(path)

The store lives in :mod:`~ralphman.registry.store`; the HTTP routes
live in :mod:`~ralphman.registry.routes`; the schema migrations live in
:mod:`ralphman.migrations.registry_migrations`.
"""

from .routes import (
    get_registry_store,
    handle_registry_delete,
    handle_registry_get,
    handle_registry_post,
    handle_registry_put,
)
from .store import (
    DEFAULT_DB_FILENAME,
    MIN_PORT,
    MAX_PORT,
    DuplicateEntryError,
    RegistryError,
    RegistryStore,
    WorkspaceNotFoundError,
)

__all__ = [
    "DEFAULT_DB_FILENAME",
    "DuplicateEntryError",
    "get_registry_store",
    "handle_registry_delete",
    "handle_registry_get",
    "handle_registry_post",
    "handle_registry_put",
    "MAX_PORT",
    "MIN_PORT",
    "RegistryError",
    "RegistryStore",
    "WorkspaceNotFoundError",
]
