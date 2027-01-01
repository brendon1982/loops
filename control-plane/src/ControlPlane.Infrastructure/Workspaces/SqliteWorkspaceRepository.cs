using ControlPlane.Application.Workspaces;
using ControlPlane.Infrastructure.Workspaces.Migrations;
using Microsoft.Data.Sqlite;

namespace ControlPlane.Infrastructure.Workspaces;

/// <summary>
/// SQLite adapter for the registry port, over the SAME <c>registry.db</c>
/// file the Python plane owns: identical schema, applied through
/// <see cref="WorkspaceMigrationRunner"/> on the connect path (migrations
/// are append-only, never edited), WAL +
/// synchronous=NORMAL connections matching the Python store's
/// conventions. Uniqueness is checked in the adapter before writing
/// (the duplicate producer), with the unique indexes as the
/// raced-writer backstop translated into the same error.
///
/// Every command runs on the async ADO.NET surface; the migration
/// bootstrap in the constructor is the deliberate synchronous
/// exception (see <see cref="Migrate"/>) — everything after connect
/// is async.
/// </summary>
public sealed class SqliteWorkspaceRepository : IWorkspaceRepository
{
    // Explicit column list: SELECT * order depends on migration order
    // (dist_dir/launch_command were added by a later migration); the
    // reader below relies on this exact order.
    private const string SelectColumns =
        "id, name, workspace_directory, data_dir, worktree_root, dist_dir, "
        + "launch_command, port, created, updated";

    private readonly string _dbPath;
    private readonly WorkspaceMigrationRunner _migrations = new();

    public SqliteWorkspaceRepository(string dataDir)
    {
        Directory.CreateDirectory(dataDir);
        _dbPath = Path.Combine(dataDir, "registry.db");
        Migrate();
    }

    private async Task<SqliteConnection> Open(SqliteConnection? existing = null,
        CancellationToken cancellationToken = default)
    {
        var connection = existing ?? new SqliteConnection($"Data Source={_dbPath}");
        if (existing is null)
        {
            await connection.OpenAsync(cancellationToken);
        }

        // WAL is a durable file property; the pragma is best-effort on
        // read-only files, never a correctness issue (mirrors the
        // Python sqlite_conn factory).
        using (var journal = connection.CreateCommand())
        {
            journal.CommandText = "PRAGMA journal_mode=WAL;";
            await journal.ExecuteNonQueryAsync(cancellationToken);
        }

        using (var sync = connection.CreateCommand())
        {
            sync.CommandText = "PRAGMA synchronous=NORMAL;";
            await sync.ExecuteNonQueryAsync(cancellationToken);
        }

        return connection;
    }

    /// <summary>
    /// Migrations run on the store's own connect path (never a raw
    /// bypass), so every connect through this adapter sees an
    /// up-to-date schema.
    ///
    /// Deliberately synchronous: the bootstrap runs once per
    /// construction, at host registration, before any request can
    /// arrive — there is no caller whose cancellation the work could
    /// observe, and making it async would force the lazy first-use
    /// connect to restructure around it. Every command AFTER this
    /// bootstrap is async.
    /// </summary>
    private void Migrate()
    {
        using var connection = Open().GetAwaiter().GetResult();
        _migrations.Migrate(connection, CancellationToken.None).GetAwaiter().GetResult();
    }

    public async Task<IReadOnlyList<WorkspaceEntry>> List(
        CancellationToken cancellationToken = default)
    {
        using var connection = await Open(cancellationToken: cancellationToken);
        using var command = connection.CreateCommand();
        command.CommandText = $"SELECT {SelectColumns} FROM workspaces ORDER BY name COLLATE NOCASE";
        using var reader = await command.ExecuteReaderAsync(cancellationToken);
        var entries = new List<WorkspaceEntry>();
        while (await reader.ReadAsync(cancellationToken))
        {
            entries.Add(ReadEntry(reader));
        }

        return entries;
    }

    public async Task<WorkspaceEntry> Get(string workspaceId,
        CancellationToken cancellationToken = default)
    {
        using var connection = await Open(cancellationToken: cancellationToken);
        using var command = connection.CreateCommand();
        command.CommandText = $"SELECT {SelectColumns} FROM workspaces WHERE id = $id";
        command.Parameters.AddWithValue("$id", workspaceId);
        using var reader = await command.ExecuteReaderAsync(cancellationToken);
        if (!await reader.ReadAsync(cancellationToken))
        {
            throw new WorkspaceNotFoundError($"Workspace not found: {workspaceId}");
        }

        return ReadEntry(reader);
    }

    public async Task<WorkspaceEntry> Insert(string workspaceId, ValidatedWorkspace fields,
        double now, CancellationToken cancellationToken = default)
    {
        using var connection = await Open(cancellationToken: cancellationToken);
        await CheckUnique(connection, workspaceId: null, fields.Name, fields.DataDir, cancellationToken);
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
            await command.ExecuteNonQueryAsync(cancellationToken);
        }
        catch (SqliteException exc) when (exc.SqliteErrorCode == 19)
        {
            // The unique-index backstop: a raced writer committed the
            // same name/data dir. Same message as the pre-write check
            // produces.
            throw new DuplicateEntryError(
                "A workspace with that name or data dir already exists.");
        }

        return await Get(workspaceId, cancellationToken);
    }

    public async Task<WorkspaceEntry> Update(string workspaceId, string excludeId,
        ValidatedWorkspace fields, double now, CancellationToken cancellationToken = default)
    {
        using var connection = await Open(cancellationToken: cancellationToken);
        // The entry must exist — a missing entry is an error, never a
        // silent no-op.
        if (await Find(connection, workspaceId, cancellationToken) is null)
        {
            throw new WorkspaceNotFoundError($"Workspace not found: {workspaceId}");
        }

        await CheckUnique(connection, excludeId, fields.Name, fields.DataDir, cancellationToken);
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
            await command.ExecuteNonQueryAsync(cancellationToken);
        }
        catch (SqliteException exc) when (exc.SqliteErrorCode == 19)
        {
            throw new DuplicateEntryError(
                "A workspace with that name or data dir already exists.");
        }

        return await Get(workspaceId, cancellationToken);
    }

    public async Task Delete(string workspaceId, CancellationToken cancellationToken = default)
    {
        using var connection = await Open(cancellationToken: cancellationToken);
        using var command = connection.CreateCommand();
        command.CommandText = "DELETE FROM workspaces WHERE id = $id";
        command.Parameters.AddWithValue("$id", workspaceId);
        if (await command.ExecuteNonQueryAsync(cancellationToken) == 0)
        {
            throw new WorkspaceNotFoundError($"Workspace not found: {workspaceId}");
        }
    }

    private static async Task<WorkspaceEntry?> Find(SqliteConnection connection, string workspaceId,
        CancellationToken cancellationToken)
    {
        using var command = connection.CreateCommand();
        command.CommandText = $"SELECT {SelectColumns} FROM workspaces WHERE id = $id";
        command.Parameters.AddWithValue("$id", workspaceId);
        using var reader = await command.ExecuteReaderAsync(cancellationToken);
        return await reader.ReadAsync(cancellationToken) ? ReadEntry(reader) : null;
    }

    /// <summary>
    /// The store's pre-write uniqueness check (the duplicate producer):
    /// name compared case-insensitively, data_dir compared with
    /// case/case-folding normalization (normcase equivalent).
    /// </summary>
    private static async Task CheckUnique(SqliteConnection connection, string? workspaceId,
        string name, string dataDir, CancellationToken cancellationToken)
    {
        using var command = connection.CreateCommand();
        command.CommandText = "SELECT id, name, data_dir FROM workspaces";
        using var reader = await command.ExecuteReaderAsync(cancellationToken);
        var lowerName = name.ToLowerInvariant();
        var normalizedDataDir = NormalizeCase(dataDir);
        while (await reader.ReadAsync(cancellationToken))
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