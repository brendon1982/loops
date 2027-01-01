using ControlPlane.Application.Workspaces;
using Microsoft.Data.Sqlite;

namespace ControlPlane.Infrastructure.Workspaces;

/// <summary>
/// SQLite adapter for the registry port, over the SAME <c>registry.db</c>
/// file the Python plane owns: identical schema (the two Python
/// migrations, replicated verbatim below, driven by <c>PRAGMA
/// user_version</c> — migrations are append-only, never edited), WAL +
/// synchronous=NORMAL connections matching the Python store's
/// conventions. Uniqueness is checked in the adapter before writing
/// (the duplicate producer), with the unique indexes as the
/// raced-writer backstop translated into the same error.
/// </summary>
public sealed class SqliteWorkspaceRepository : IWorkspaceRepository
{
    // Explicit column list: SELECT * order depends on migration order
    // (dist_dir/launch_command were added last); the reader below relies
    // on this exact order.
    private const string SelectColumns =
        "id, name, workspace_directory, data_dir, worktree_root, dist_dir, "
        + "launch_command, port, created, updated";

    private readonly string _dbPath;

    public SqliteWorkspaceRepository(string dataDir)
    {
        Directory.CreateDirectory(dataDir);
        _dbPath = Path.Combine(dataDir, "registry.db");
        Migrate();
    }

    private SqliteConnection Open()
    {
        var connection = new SqliteConnection($"Data Source={_dbPath}");
        connection.Open();
        // WAL is a durable file property; the pragma is best-effort on
        // read-only files, never a correctness issue (mirrors the
        // Python sqlite_conn factory).
        using (var journal = connection.CreateCommand())
        {
            journal.CommandText = "PRAGMA journal_mode=WAL;";
            journal.ExecuteNonQuery();
        }

        using (var sync = connection.CreateCommand())
        {
            sync.CommandText = "PRAGMA synchronous=NORMAL;";
            sync.ExecuteNonQuery();
        }

        return connection;
    }

    private void Migrate()
    {
        using var connection = Open();
        var version = ReadUserVersion(connection);
        if (version < 1)
        {
            using var transaction = connection.BeginTransaction();
            // Python migration 1: "create workspaces registry table".
            Execute(connection, transaction,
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
                """);
            Execute(connection, transaction,
                "CREATE UNIQUE INDEX IF NOT EXISTS workspaces_name_unique "
                + "ON workspaces (name)");
            Execute(connection, transaction,
                "CREATE UNIQUE INDEX IF NOT EXISTS workspaces_data_dir_unique "
                + "ON workspaces (data_dir)");
            SetUserVersion(connection, transaction, 1);
            transaction.Commit();
        }

        if (version < 2)
        {
            using var transaction = connection.BeginTransaction();
            // Python migration 2: "add dist location and launch command
            // to workspaces". SQLite backfills existing rows with the
            // column default automatically.
            Execute(connection, transaction,
                "ALTER TABLE workspaces ADD COLUMN dist_dir TEXT NOT NULL DEFAULT ''");
            Execute(connection, transaction,
                "ALTER TABLE workspaces ADD COLUMN launch_command TEXT NOT NULL DEFAULT ''");
            SetUserVersion(connection, transaction, 2);
            transaction.Commit();
        }
    }

    private static long ReadUserVersion(SqliteConnection connection)
    {
        using var command = connection.CreateCommand();
        command.CommandText = "PRAGMA user_version;";
        return Convert.ToInt64(command.ExecuteScalar());
    }

    private static void SetUserVersion(SqliteConnection connection, SqliteTransaction transaction, long version)
    {
        using var command = connection.CreateCommand();
        command.Transaction = transaction;
        command.CommandText = $"PRAGMA user_version = {version};";
        command.ExecuteNonQuery();
    }

    private static void Execute(SqliteConnection connection, SqliteTransaction transaction, string sql)
    {
        using var command = connection.CreateCommand();
        command.Transaction = transaction;
        command.CommandText = sql;
        command.ExecuteNonQuery();
    }

    public IReadOnlyList<WorkspaceEntry> List()
    {
        using var connection = Open();
        using var command = connection.CreateCommand();
        command.CommandText = $"SELECT {SelectColumns} FROM workspaces ORDER BY name COLLATE NOCASE";
        using var reader = command.ExecuteReader();
        var entries = new List<WorkspaceEntry>();
        while (reader.Read())
        {
            entries.Add(ReadEntry(reader));
        }

        return entries;
    }

    public WorkspaceEntry Get(string workspaceId)
    {
        using var connection = Open();
        using var command = connection.CreateCommand();
        command.CommandText = $"SELECT {SelectColumns} FROM workspaces WHERE id = $id";
        command.Parameters.AddWithValue("$id", workspaceId);
        using var reader = command.ExecuteReader();
        if (!reader.Read())
        {
            throw new WorkspaceNotFoundError($"Workspace not found: {workspaceId}");
        }

        return ReadEntry(reader);
    }

    public WorkspaceEntry Insert(string workspaceId, ValidatedWorkspace fields, double now)
    {
        using var connection = Open();
        CheckUnique(connection, workspaceId: null, fields.Name, fields.DataDir);
        try
        {
            using var command = connection.CreateCommand();
            command.CommandText =
                "INSERT INTO workspaces (id, name, workspace_directory, "
                + "data_dir, worktree_root, dist_dir, launch_command, "
                + "port, created, updated) "
                + "VALUES ($id, $name, $workspace_directory, $data_dir, "
                + "$worktree_root, $dist_dir, $launch_command, $port, $created, $updated)";
            command.Parameters.AddWithValue("$id", workspaceId);
            BindFields(command, fields);
            command.Parameters.AddWithValue("$created", now);
            command.Parameters.AddWithValue("$updated", now);
            command.ExecuteNonQuery();
        }
        catch (SqliteException exc) when (exc.SqliteErrorCode == 19)
        {
            // The unique-index backstop: a raced writer committed the
            // same name/data dir. Same message as the pre-write check
            // produces.
            throw new DuplicateEntryError(
                "A workspace with that name or data dir already exists.");
        }

        return Get(workspaceId);
    }

    public WorkspaceEntry Update(string workspaceId, string excludeId, ValidatedWorkspace fields, double now)
    {
        using var connection = Open();
        // The entry must exist — a missing entry is an error, never a
        // silent no-op.
        if (Find(connection, workspaceId) is null)
        {
            throw new WorkspaceNotFoundError($"Workspace not found: {workspaceId}");
        }

        CheckUnique(connection, excludeId, fields.Name, fields.DataDir);
        try
        {
            using var command = connection.CreateCommand();
            command.CommandText =
                "UPDATE workspaces SET name = $name, workspace_directory = $workspace_directory, "
                + "data_dir = $data_dir, worktree_root = $worktree_root, dist_dir = $dist_dir, "
                + "launch_command = $launch_command, port = $port, updated = $updated WHERE id = $id";
            command.Parameters.AddWithValue("$id", workspaceId);
            BindFields(command, fields);
            command.Parameters.AddWithValue("$updated", now);
            command.ExecuteNonQuery();
        }
        catch (SqliteException exc) when (exc.SqliteErrorCode == 19)
        {
            throw new DuplicateEntryError(
                "A workspace with that name or data dir already exists.");
        }

        return Get(workspaceId);
    }

    public void Delete(string workspaceId)
    {
        using var connection = Open();
        using var command = connection.CreateCommand();
        command.CommandText = "DELETE FROM workspaces WHERE id = $id";
        command.Parameters.AddWithValue("$id", workspaceId);
        if (command.ExecuteNonQuery() == 0)
        {
            throw new WorkspaceNotFoundError($"Workspace not found: {workspaceId}");
        }
    }

    private static WorkspaceEntry? Find(SqliteConnection connection, string workspaceId)
    {
        using var command = connection.CreateCommand();
        command.CommandText = $"SELECT {SelectColumns} FROM workspaces WHERE id = $id";
        command.Parameters.AddWithValue("$id", workspaceId);
        using var reader = command.ExecuteReader();
        return reader.Read() ? ReadEntry(reader) : null;
    }

    /// <summary>
    /// The store's pre-write uniqueness check (the duplicate producer):
    /// name compared case-insensitively, data_dir compared with
    /// case/case-folding normalization (normcase equivalent).
    /// </summary>
    private static void CheckUnique(SqliteConnection connection, string? workspaceId, string name, string dataDir)
    {
        using var command = connection.CreateCommand();
        command.CommandText = "SELECT id, name, data_dir FROM workspaces";
        using var reader = command.ExecuteReader();
        var lowerName = name.ToLowerInvariant();
        var normalizedDataDir = NormalizeCase(dataDir);
        while (reader.Read())
        {
            var rowId = reader.GetString(0);
            if (workspaceId is not null && rowId == workspaceId)
            {
                continue;
            }

            if (string.Equals(reader.GetString(1), name, StringComparison.OrdinalIgnoreCase))
            {
                throw new DuplicateEntryError($"A workspace named '{name}' already exists.");
            }

            if (string.Equals(NormalizeCase(reader.GetString(2)), normalizedDataDir, StringComparison.Ordinal))
            {
                throw new DuplicateEntryError($"Another workspace already uses the data dir: {dataDir}");
            }
        }
    }

    /// <summary>
    /// normcase equivalent: on Windows, case folding plus flipping
    /// path separators (SQLite rows already store the normpath'd form,
    /// so separators match; the fold is what compares).
    /// </summary>
    private static string NormalizeCase(string value) => value.ToLowerInvariant();

    private static void BindFields(SqliteCommand command, ValidatedWorkspace fields)
    {
        command.Parameters.AddWithValue("$name", fields.Name);
        command.Parameters.AddWithValue("$workspace_directory", fields.WorkspaceDirectory);
        command.Parameters.AddWithValue("$data_dir", fields.DataDir);
        command.Parameters.AddWithValue("$worktree_root", fields.WorktreeRoot);
        command.Parameters.AddWithValue("$dist_dir", fields.DistDir);
        command.Parameters.AddWithValue("$launch_command", fields.LaunchCommand);
        command.Parameters.AddWithValue("$port", fields.Port);
    }

    private static WorkspaceEntry ReadEntry(SqliteDataReader reader) => new(
        reader.GetString(0),
        reader.GetString(1),
        reader.GetString(2),
        reader.GetString(3),
        reader.GetString(4),
        reader.GetString(5),
        reader.GetString(6),
        reader.GetInt64(7),
        reader.GetDouble(8),
        reader.GetDouble(9));
}
