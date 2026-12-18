#!/usr/bin/env python3
"""Schema migrations for the control plane's workspace registry database.

Single table (``workspaces``), two migrations. The table lives in the
control plane's OWN database — the registry store's SQLite file under the
control plane's data dir — never inside any workspace's data location:
the control plane owns no board/chat/goal data (see the multi-workspace
plan's settled topology decision).

The schema is registered in the default registry under the name
``"workspace-registry"`` as soon as this module is imported; look it up
with ``migrations.get_schema("workspace-registry")``.

Uniqueness (one entry per name, one entry per data location) is
enforced by the store before writing — the store's pre-write check is
what produces the API's 409s — and additionally by the unique indexes
below, so a raced writer fails loudly at the database level instead of
silently duplicating an entry.
"""

from __future__ import annotations

try:
    from ralphman import migrations
except ImportError:  # running with ralphman/ itself on sys.path (server)
    import migrations

try:
    from ralphman.migrations.helpers import add_column
except ImportError:  # running with ralphman/ itself on sys.path (server)
    from migrations.helpers import add_column


@migrations.migration(1, "create workspaces registry table")
def _create_workspaces_table(conn):
    # Registry record fields (see the multi-workspace plan): a stable id,
    # a user-facing unique name, the absolute workspace directory, the
    # absolute data location, an optional worktree root (empty string =
    # the worktree feature is disabled for this workspace), the port its
    # server instance runs on, and created/updated timestamps.
    # The unique indexes back the store's uniqueness rules at the
    # database level: SQLite treats NULLs as distinct in a unique index,
    # which is why ``worktree_root`` is NOT NULL DEFAULT '' instead of
    # NULL — every entry then participates in the index.
    conn.execute(
        """CREATE TABLE IF NOT EXISTS workspaces (
               id TEXT PRIMARY KEY,
               name TEXT NOT NULL,
               workspace_directory TEXT NOT NULL,
               data_dir TEXT NOT NULL,
               worktree_root TEXT NOT NULL DEFAULT '',
               port INTEGER NOT NULL,
               created REAL NOT NULL,
               updated REAL NOT NULL
           )"""
    )
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS workspaces_name_unique "
        "ON workspaces (name)")
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS workspaces_data_dir_unique "
        "ON workspaces (data_dir)")


#: The registry database schema. One row per registry entry.
@migrations.migration(2, "add dist location and launch command to workspaces")
def _add_dist_and_launch_columns(conn):
    # The final multi-workspace layout, described per entry: the dist
    # location (the distribution artifact whose server.py launches the
    # instance; empty string = the control plane's own checkout runs
    # it) and the launch command template (the argv the instance is
    # launched with; empty string = the derived command built from the
    # entry's own fields). Additive with defaults: existing entries
    # keep working through the derivation fallbacks.
    add_column(conn, "workspaces", "dist_dir",
               "TEXT NOT NULL DEFAULT ''")
    add_column(conn, "workspaces", "launch_command",
               "TEXT NOT NULL DEFAULT ''")


#: The registry database schema. One row per registry entry.
WORKSPACE_REGISTRY_SCHEMA = migrations.Schema(
    "workspace-registry", [_create_workspaces_table, _add_dist_and_launch_columns])

migrations.register(WORKSPACE_REGISTRY_SCHEMA)
