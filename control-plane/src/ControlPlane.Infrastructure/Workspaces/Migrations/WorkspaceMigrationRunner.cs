using Microsoft.Data.Sqlite;

namespace ControlPlane.Infrastructure.Workspaces.Migrations;

/// <summary>
/// Applies pending workspace schema migrations in order. Reads
/// <c>user_version</c>, then runs every migration whose version is
/// ahead of it — each in its own transaction, stamping the new version
/// inside that transaction so a failed migration rolls back the schema
/// work and the version bump together. Already-applied migrations are
/// never re-run; the list is append-only.
/// </summary>
public sealed class WorkspaceMigrationRunner
{
    private readonly IReadOnlyList<WorkspaceMigration> _migrations;

    public WorkspaceMigrationRunner()
        : this(WorkspaceMigrations.All)
    {
    }

    internal WorkspaceMigrationRunner(IReadOnlyList<WorkspaceMigration> migrations)
    {
        _migrations = migrations;
    }

    public async Task Migrate(SqliteConnection connection, CancellationToken cancellationToken)
    {
        var version = await ReadUserVersion(connection, cancellationToken);
        foreach (var migration in _migrations.Where(m => m.Version > version))
        {
            using var transaction = connection.BeginTransaction();
            await migration.Apply(connection, transaction);
            await SetUserVersion(connection, transaction, migration.Version, cancellationToken);
            transaction.Commit();
        }
    }

    private static async Task<long> ReadUserVersion(SqliteConnection connection,
        CancellationToken cancellationToken)
    {
        using var command = connection.CreateCommand();
        command.CommandText = "PRAGMA user_version;";
        return Convert.ToInt64(await command.ExecuteScalarAsync(cancellationToken));
    }

    private static async Task SetUserVersion(SqliteConnection connection,
        SqliteTransaction transaction, long version, CancellationToken cancellationToken)
    {
        using var command = connection.CreateCommand();
        command.Transaction = transaction;
        command.CommandText = $"PRAGMA user_version = {version};";
        await command.ExecuteNonQueryAsync(cancellationToken);
    }
}