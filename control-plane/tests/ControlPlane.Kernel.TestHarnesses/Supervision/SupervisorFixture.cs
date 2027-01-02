using ControlPlane.Kernel.TestHarnesses.Workspaces;
using ControlPlane.Kernel.TestHarnesses.Testing;
using ControlPlane.Application.Supervision;
using ControlPlane.Application.Workspaces;

namespace ControlPlane.Kernel.TestHarnesses.Supervision;

/// <summary>
/// The supervisor fixture under its standard wiring. The fixture
/// OWNS its fakes — spawner, liveness, monotonic clock, log,
/// interpreter, and the virtual sleeper over the clock — plus a temp
/// data dir (dispose removes it), the repo's real server.py directory
/// (so the derived argv resolves exactly as in production), and the
/// bound address. Tests construct it directly:
/// <c>using var fx = SupervisorFixture.Create();</c>
/// </summary>
public sealed class SupervisorFixture : IDisposable
{
    /// <summary>The builder-default entry id ("alpha"-shaped entry).</summary>
    public static string AlphaId { get; } = new('a', 32);

    private SupervisorFixture(TempDataDirFixture dataDir, string? controlPlaneBase,
        IInterpreterResolver? interpreter)
    {
        DataDir = dataDir;
        Spawner = new SupervisionFakes.FakeSpawner();
        Liveness = new SupervisionFakes.FakeLiveness();
        Clock = new SupervisionFakes.FakeClock();
        Log = new SupervisionFakes.FakeLog();
        Interpreter = interpreter ?? new SupervisionFakes.FixedInterpreter();
        Supervisor = new InstanceSupervisor(Spawner, Liveness, Clock,
            new SupervisionFakes.VirtualSleeper(Clock), Log, Interpreter)
        {
            DataDir = dataDir.DataDir,
            DefaultServerDirectory = RepoServerDirectory(),
            ControlPlaneBase = controlPlaneBase,
        };
    }

    /// <summary>The fixture under the standard wiring: default server
    /// directory, data dir, bound address, and a fixed interpreter
    /// (the resolver seam — the builder never pokes the environment
    /// itself).</summary>
    public static SupervisorFixture Create(
        string? controlPlaneBase = "http://127.0.0.1:8100",
        IInterpreterResolver? interpreter = null) =>
        new(TempDataDirFixture.Create(), controlPlaneBase, interpreter);

    public TempDataDirFixture DataDir { get; }

    public SupervisionFakes.FakeSpawner Spawner { get; }

    public SupervisionFakes.FakeLiveness Liveness { get; }

    public SupervisionFakes.FakeClock Clock { get; }

    public SupervisionFakes.FakeLog Log { get; }

    public IInterpreterResolver Interpreter { get; }

    public InstanceSupervisor Supervisor { get; }

    /// <summary>An entry-shaped factory over the fixture's defaults
    /// (the "alpha" entry supervision asserts on).</summary>
    public WorkspaceEntry Entry(
        string distDir = "", string launchCommand = "", long port = 8123) =>
        WorkspaceEntryBuilder.Create()
            .WithName("alpha")
            .WithWorkspaceDirectory("C:/workspaces/alpha")
            .WithDataDir("C:/workspaces/alpha-data")
            .WithDistDir(distDir)
            .WithLaunchCommand(launchCommand)
            .WithPort(port)
            .Build();

    public void Dispose() => DataDir.Dispose();

    private static string RepoServerDirectory()
    {
        for (var directory = new DirectoryInfo(AppContext.BaseDirectory);
             directory is not null;
             directory = directory.Parent)
        {
            var candidate = Path.Combine(directory.FullName, "src", "ralphman");
            if (File.Exists(Path.Combine(candidate, "server.py")))
            {
                return candidate;
            }
        }

        throw new InvalidOperationException("server.py not found above the test binary.");
    }
}