using Microsoft.Data.Sqlite;

namespace ControlPlane.Infrastructure.Workspaces.Migrations;

/// <summary>
/// One schema migration as a discrete, named, append-only unit: the
/// <see cref="Version"/> it brings the database to, and the SQL work
/// (executed inside the migration's own transaction) that gets it
/// there. Migrations are never edited after shipping — a schema change
/// is a NEW migration at the next version number.
/// </summary>
/// <param name="Version">The user_version this migration produces.</param>
/// <param name="Name">What the migration does, in prose.</param>
/// <param name="Apply">The schema work, on the migration's transaction.</param>
public sealed record WorkspaceMigration(
    long Version,
    string Name,
    Action<SqliteConnection, SqliteTransaction> Apply)
{
    /// <summary>
    /// Runs one statement on the migration's transaction.
    /// </summary>
    public static void Execute(SqliteConnection connection, SqliteTransaction transaction, string sql)
    {
        using var command = connection.CreateCommand();
        command.Transaction = transaction;
        command.CommandText = sql;
        command.ExecuteNonQuery();
    }
}
