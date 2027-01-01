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

    public void Migrate(SqliteConnection connection)
    {
        var version = ReadUserVersion(connection);
        foreach (var migration in _migrations.Where(m => m.Version > version))
        {
            using var transaction = connection.BeginTransaction();
            migration.Apply(connection, transaction);
            SetUserVersion(connection, transaction, migration.Version);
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
}
