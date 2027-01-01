namespace ControlPlane.Infrastructure.Workspaces.Migrations;

/// <summary>
/// The registry schema's migration list, in version order. Append-only:
/// a schema change is a new entry at the next version, never an edit of
/// a shipped one (same file the Python plane reads; the shape must stay
/// schema-compatible).
/// </summary>
public static class WorkspaceMigrations
{
    public static IReadOnlyList<WorkspaceMigration> All { get; } =
    [
        new(
            Version: 1,
            Name: "create workspaces registry table",
            Apply: async (connection, transaction) =>
            {
                await WorkspaceMigration.ExecuteAsync(connection, transaction,
                    """
                    CREATE TABLE IF NOT EXISTS workspaces (
                        id TEXT PRIMARY KEY,
                        name TEXT NOT NULL,
                        workspace_directory TEXT NOT NULL,
                        data_dir TEXT NOT NULL,
                        worktree_root TEXT NOT NULL DEFAULT '',
                        port INTEGER NOT NULL,
                        created REAL NOT NULL,
                        updated REAL NOT NULL
                    )
                    """, cancellationToken: CancellationToken.None);
                await WorkspaceMigration.ExecuteAsync(connection, transaction,
                    "CREATE UNIQUE INDEX IF NOT EXISTS workspaces_name_unique "
                    + "ON workspaces (name)", cancellationToken: CancellationToken.None);
                await WorkspaceMigration.ExecuteAsync(connection, transaction,
                    "CREATE UNIQUE INDEX IF NOT EXISTS workspaces_data_dir_unique "
                    + "ON workspaces (data_dir)", cancellationToken: CancellationToken.None);
            }),
        new(
            Version: 2,
            Name: "add dist location and launch command to workspaces",
            // SQLite backfills existing rows with the column default
            // automatically.
            Apply: async (connection, transaction) =>
            {
                await WorkspaceMigration.ExecuteAsync(connection, transaction,
                    "ALTER TABLE workspaces ADD COLUMN dist_dir TEXT NOT NULL DEFAULT ''",
                    cancellationToken: CancellationToken.None);
                await WorkspaceMigration.ExecuteAsync(connection, transaction,
                    "ALTER TABLE workspaces ADD COLUMN launch_command TEXT NOT NULL DEFAULT ''",
                    cancellationToken: CancellationToken.None);
            }),
    ];
}
