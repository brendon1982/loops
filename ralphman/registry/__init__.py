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
live in :mod:`~ralphman.registry.routes`; instance supervision (launch /
status / stop of the workspace server processes) lives in
:mod:`~ralphman.registry.launch`; the schema migrations live in
:mod:`ralphman.migrations.registry_migrations`.
"""

from .launch import (
    STOP_GRACE_SECONDS,
    LaunchManager,
    build_launch_command,
    spawn_detached,
)
from .routes import (
    get_launch_manager,
    get_registry_store,
    handle_registry_delete,
    handle_registry_get,
    handle_registry_post,
    handle_registry_put,
    handle_workspace_instance_get,
    handle_workspace_instance_post,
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
    "build_launch_command",
    "DEFAULT_DB_FILENAME",
    "DuplicateEntryError",
    "get_launch_manager",
    "get_registry_store",
    "handle_registry_delete",
    "handle_registry_get",
    "handle_registry_post",
    "handle_registry_put",
    "handle_workspace_instance_get",
    "handle_workspace_instance_post",
    "LaunchManager",
    "MAX_PORT",
    "MIN_PORT",
    "RegistryError",
    "RegistryStore",
    "spawn_detached",
    "STOP_GRACE_SECONDS",
    "WorkspaceNotFoundError",
]
