using ControlPlane.Infrastructure.Workspaces;
using ControlPlane.Infrastructure.Workspaces.Migrations;
using ControlPlane.Kernel.TestHarnesses.Clocks;
using ControlPlane.Kernel.TestHarnesses.Ports;
using ControlPlane.Kernel.TestHarnesses.Shell;
using ControlPlane.Kernel.TestHarnesses.Supervision;
using ControlPlane.Kernel.TestHarnesses.Testing;
using ControlPlane.Kernel.TestHarnesses.Workspaces;
using Microsoft.Data.Sqlite;

namespace ControlPlane.Infrastructure.Tests.Workspaces;

/// <summary>
/// The migration runner's step-up discipline: a database already at a
/// previous version (with rows) migrates forward to the current schema
/// on the repository's own connect path — no migration is re-run, the
/// schema and user_version end at the latest, and existing rows
/// survive with the new columns backfilled. A fresh database comes up
/// at the latest version in one construction.
/// </summary>
[TestFixture]
public class WorkspaceMigrationStepUpTests
{
    [Test]
    public async Task An_existing_version_1_database_migrates_to_the_latest_schema_on_first_connect()
    {
        using var dir = TempDataDirFixture.Create();
        var dbPath = Path.Combine(dir.DataDir, "registry.db");
        SeedVersionOneDatabase(dbPath);

        // First connect through the repository runs the pending migrations.
        var repository = new SqliteWorkspaceRepository(dir.DataDir);

        Assert.That(await repository.List(), Is.Empty);
        using (var connection = Open(dbPath))
        {
            Assert.That(ReadUserVersion(connection), Is.EqualTo(LatestVersion));
            Assert.That(TableColumns(connection), Does.Contain("dist_dir").And.Contain("launch_command"));
        }

        // Connecting again re-runs nothing: the version is already
        // current and the schema is untouched.
        var again = new SqliteWorkspaceRepository(dir.DataDir);
        Assert.That(await again.List(), Is.Empty);
    }

    [Test]
    public async Task Existing_rows_survive_the_step_up_with_backfilled_columns()
    {
        using var dir = TempDataDirFixture.Create();
        var dbPath = Path.Combine(dir.DataDir, "registry.db");
        SeedVersionOneDatabase(dbPath);
        SeedWorkspaceRow(dbPath, id: "legacy", name: "legacy");

        // Touching the repository proves the migrated schema serves a
        // read: the step-up's connect must not lose the legacy row.
        var repository = new SqliteWorkspaceRepository(dir.DataDir);
        Assert.That(await repository.List(), Has.Count.EqualTo(1));

        using var connection = Open(dbPath);
        using var command = connection.CreateCommand();
        command.CommandText = "SELECT name, dist_dir, launch_command FROM workspaces WHERE id = 'legacy'";
        using var reader = command.ExecuteReader();
        Assert.That(reader.Read(), Is.True);
        Assert.Multiple(() =>
        {
            Assert.That(reader.GetString(0), Is.EqualTo("legacy"));
            Assert.That(reader.GetString(1), Is.EqualTo(""));
            Assert.That(reader.GetString(2), Is.EqualTo(""));
        });
    }

    [Test]
    public async Task A_fresh_database_comes_up_at_the_latest_version()
    {
        using var dir = TempDataDirFixture.Create();

        var repository = new SqliteWorkspaceRepository(dir.DataDir);
        Assert.That(await repository.List(), Is.Empty);

        using var connection = Open(Path.Combine(dir.DataDir, "registry.db"));
        Assert.That(ReadUserVersion(connection), Is.EqualTo(LatestVersion));
        Assert.That(TableColumns(connection), Does.Contain("dist_dir").And.Contain("launch_command"));
    }

    private static long LatestVersion => WorkspaceMigrations.All.Max(m => m.Version);

    private static SqliteConnection Open(string dbPath)
    {
        var connection = new SqliteConnection($"Data Source={dbPath}");
        connection.Open();
        return connection;
    }

    /// <summary>
    /// Builds the database at the PREVIOUS schema version (one before
    /// latest) by hand — the exact state a pre-upgrade database would
    /// be in — with the version-1 migration's statements.
    /// </summary>
    private static void SeedVersionOneDatabase(string dbPath)
    {
        var stepUpVersion = LatestVersion - 1;
        using var connection = Open(dbPath);
        foreach (var migration in WorkspaceMigrations.All.Where(m => m.Version <= stepUpVersion))
        {
            using var transaction = connection.BeginTransaction();
            migration.Apply(connection, transaction).GetAwaiter().GetResult();
            SetUserVersion(connection, transaction, migration.Version);
            transaction.Commit();
        }
    }

    private static void SeedWorkspaceRow(string dbPath, string id, string name)
    {
        using var connection = Open(dbPath);
        using var command = connection.CreateCommand();
        command.CommandText =
            "INSERT INTO workspaces (id, name, workspace_directory, data_dir, "
            + "worktree_root, port, created, updated) "
            + "VALUES ($id, $name, 'C:/wd', 'C:/data', '', 8080, 0, 0)";
        command.Parameters.AddWithValue("$id", id);
        command.Parameters.AddWithValue("$name", name);
        command.ExecuteNonQuery();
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

    private static List<string> TableColumns(SqliteConnection connection)
    {
        using var command = connection.CreateCommand();
        command.CommandText = "PRAGMA table_info(workspaces);";
        using var reader = command.ExecuteReader();
        var columns = new List<string>();
        while (reader.Read())
        {
            columns.Add(reader.GetString(1));
        }

        return columns;
    }
}
