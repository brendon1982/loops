using ControlPlane.Application.Supervision;
using ControlPlane.Application.Workspaces;
using ControlPlane.Infrastructure.Workspaces;
using ControlPlane.Kernel.Ports;

namespace ControlPlane.Kernel.TestHarnesses.Fixtures;

/// <summary>
/// The registry fixture under test: the CRUD use cases over the real
/// SQLite adapter on its own temp data dir, with id/timestamp
/// generation behind injected fakes (deterministic ids and virtual
/// time) and a scripted delete-gate probe. Per-test construction —
/// no shared state; dispose removes the temp dir.
/// </summary>
public sealed class RegistryFixture : IDisposable
{
    private RegistryFixture(TempDataDirFixture dataDir)
    {
        DataDir = dataDir;
        Clock = new SettableRegistryClock();
        UseCases = new WorkspaceUseCases(
            new SqliteWorkspaceRepository(DataDir.DataDir), new SequenceIdGenerator(),
            Clock, RunningProbe);
    }

    public TempDataDirFixture DataDir { get; }

    public WorkspaceUseCases UseCases { get; }

    /// <summary>The clock's current virtual Unix seconds — advance it to drive timestamps.</summary>
    public SettableRegistryClock Clock { get; }

    /// <summary>The running-instance probe the delete gate consults.</summary>
    public FakeRunningProbe RunningProbe { get; } = new();

    public static RegistryFixture Create() => new(TempDataDirFixture.Create());

    /// <summary>A registry-entry patch for the "alpha" entry: the fluent
    /// surface of the CRUD tests ("alpha" name/dirs, port 8080 default).</summary>
    public WorkspacePatch AlphaPatch(
        string? worktreeRoot = null, string? distDir = null, long? port = 8080)
        => new(
            StringField.Of("alpha"), StringField.Of("C:/wd/alpha"),
            StringField.Of("C:/data/alpha"), StringField.Of(worktreeRoot),
            StringField.Of(distDir), StringField.Omitted, LongField.Of(port));

    /// <summary>Creates the "alpha" entry through the use cases.</summary>
    public WorkspaceEntry CreateAlpha() => UseCases.Create(AlphaPatch());

    public void Dispose() => DataDir.Dispose();

    /// <summary>Deterministic per-call ids (000...0, 000...1, ...) —
    /// a fixed sequence instead of random uuid4s.</summary>
    public sealed class SequenceIdGenerator : IIdGenerator
    {
        private int _sequence;

        public string NewId() => _sequence++.ToString("x32");
    }

    /// <summary>Virtual wall clock the tests drive directly.</summary>
    public sealed class SettableRegistryClock : IRegistryClock
    {
        public double NowUnixSeconds { get; set; } = 1_700_000_000.5;
    }

    /// <summary>
    /// Scripted running probe for the delete gate: "running" is a set
    /// the test drives directly — no process is ever spawned.
    /// </summary>
    public sealed class FakeRunningProbe : IInstanceRunningProbe
    {
        public HashSet<string> RunningIds { get; } = [];

        public bool IsRunning(string entryId) => RunningIds.Contains(entryId);
    }
}
