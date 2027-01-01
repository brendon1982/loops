#!/usr/bin/env python3
"""The control plane's workspace registry: store package.

The registry is the control plane's one persistent surface — a record
of every workspace this machine knows about: its final layout (name,
workspace directory, data location, optional dist location, optional
launch command template, optional worktree root, port). The drift
check (:mod:`~ralphman.registry.drift`) compares a declared layout
against the filesystem. The control plane deliberately owns NO
board/chat/goal data; those stay in each workspace's own server (see
the multi-workspace plan's settled topology decision).

The package re-exports the store's public API so callers can use
either spelling::

    from ralphman import registry
    registry.RegistryStore(path)

The store lives in :mod:`~ralphman.registry.store`; the HTTP routes
live in :mod:`~ralphman.registry.routes`; instance supervision (launch /
status / stop of the workspace server processes) lives in
:mod:`~ralphman.registry.launch`; the declared-layout drift check lives
in :mod:`~ralphman.registry.drift`; the schema migrations live in
:mod:`ralphman.migrations.registry_migrations`.
"""

from .defaults import (
    default_data_dir,
    default_port,
    platform_app_data_root,
    workspace_slug,
)
from .drift import check_entry_drift, check_registry_drift
from .launch import (
    STOP_GRACE_SECONDS,
    LaunchManager,
    build_launch_command,
    default_server_root,
    derive_launch_command,
    resolve_python_interpreter,
    spawn_detached,
)
from .routes import (
    get_launch_manager,
    get_registry_store,
    handle_peers_events_get,
    handle_peers_get,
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
    "check_entry_drift",
    "check_registry_drift",
    "DEFAULT_DB_FILENAME",
    "default_data_dir",
    "default_port",
    "default_server_root",
    "derive_launch_command",
    "resolve_python_interpreter",
    "DuplicateEntryError",
    "get_launch_manager",
    "get_registry_store",
    "handle_peers_events_get",
    "handle_peers_get",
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
    "platform_app_data_root",
    "spawn_detached",
    "STOP_GRACE_SECONDS",
    "workspace_slug",
    "WorkspaceNotFoundError",
]
