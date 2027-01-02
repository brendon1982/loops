using ControlPlane.Kernel.TestHarnesses.Clocks;
using ControlPlane.Kernel.TestHarnesses.Testing;
using ControlPlane.Application.Supervision;
using ControlPlane.Application.Workspaces;
using ControlPlane.Infrastructure.Workspaces;
using ControlPlane.Kernel.Ports;

namespace ControlPlane.Kernel.TestHarnesses.Workspaces;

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
        Clock = new FakeClock();
        UseCases = new WorkspaceUseCases(
            new SqliteWorkspaceRepository(DataDir.DataDir), new SequenceIdGenerator(),
            Clock, RunningProbe);
    }

    public TempDataDirFixture DataDir { get; }

    public WorkspaceUseCases UseCases { get; }

    /// <summary>The virtual wall clock — advance it (e.g. <c>AddOneHour()</c>) to drive timestamps.</summary>
    public FakeClock Clock { get; }

    /// <summary>The running-instance probe the delete gate consults.</summary>
    public FakeRunningProbe RunningProbe { get; } = new();

    public static RegistryFixture Create() => new(TempDataDirFixture.Create());

    /// <summary>Creates the "alpha" entry through the use cases —
    /// fixture sugar over the patch builder (the CRUD tests' shape:
    /// "alpha" name/dirs, port 8080).</summary>
    public Task<WorkspaceEntry> CreateAlpha() => UseCases.Create(AlphaPatch);

    /// <summary>The "alpha" patch the CRUD tests build on.</summary>
    public static WorkspacePatch AlphaPatch => WorkspacePatchBuilder.Create()
        .WithName("alpha")
        .WithWorkspaceDirectory("C:/wd/alpha")
        .WithDataDir("C:/data/alpha")
        .WithWorktreeRoot("")
        .WithDistDir("")
        .WithPort(8080)
        .Build();

    public void Dispose() => DataDir.Dispose();

    /// <summary>Deterministic per-call ids (000...0, 000...1, ...) —
    /// a fixed sequence instead of random uuid4s.</summary>
    public sealed class SequenceIdGenerator : IIdGenerator
    {
        private int _sequence;

        public string NewId() => _sequence++.ToString("x32");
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
