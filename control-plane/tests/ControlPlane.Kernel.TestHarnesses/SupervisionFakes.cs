using System.Globalization;
using ControlPlane.Application.Supervision;
using ControlPlane.Application.Workspaces;
using ControlPlane.Kernel.TestHarnesses.Fixtures;
using ControlPlane.Kernel.Ports;

namespace ControlPlane.Kernel.TestHarnesses;

/// <summary>
/// Supervision fakes and the DSL that makes fixtures readable: a fake
/// spawner (records argv, never boots a real process), a fake
/// liveness probe (scripted pid set), a fake monotonic clock with a
/// virtual sleeper, and a capturing log. Every supervision test
/// injects these — no real process is ever spawned in unit tests.
/// </summary>
public static class SupervisionFakes
{
    /// <summary>Entry-shaped factory for the supervision tests —
    /// sugar over the shared entry builder's domain-valid defaults.</summary>
    public static WorkspaceEntry Entry(
        string name = "alpha",
        string workspaceDirectory = "C:/workspaces/alpha",
        string dataDir = "C:/workspaces/alpha-data",
        long port = 8123,
        string distDir = "",
        string launchCommand = "",
        string? id = null)
    {
        var builder = WorkspaceEntryBuilder.Create()
            .WithName(name)
            .WithWorkspaceDirectory(workspaceDirectory)
            .WithDataDir(dataDir)
            .WithDistDir(distDir)
            .WithLaunchCommand(launchCommand)
            .WithPort(port);
        return (id is null ? builder : builder.WithId(id)).Build();
    }

    /// <summary>
    /// Records every spawned argv; hands out scripted fakes. NUnit
    /// runs fixtures in one instance per test, so the recorder starts
    /// empty for every test.
    /// </summary>
    public sealed class FakeSpawner : IProcessSpawner
    {
        public List<IReadOnlyList<string>> Argvs { get; } = [];
        public Func<IReadOnlyList<string>, SupervisedProcess>? Factory { get; set; }

        /// <summary>The most recently spawned process (for assertions).</summary>
        public SupervisedProcess? Last { get; private set; }

        public SupervisedProcess Spawn(IReadOnlyList<string> argv)
        {
            Argvs.Add(argv);
            Last = Factory?.Invoke(argv)
                ?? new SupervisedProcess(4242, new FakeProcess());
            return Last;
        }
    }

    /// <summary>
    /// Scripted process: the liveness answer comes from the fake probe
    /// (the pid set), while terminate/kill drive the exit surface the
    /// grace loop reads.
    /// </summary>
    public sealed class FakeProcess : ISupervisedProcess
    {
        public int Pid { get; set; } = 4242;
        public bool ExitOnGraceful { get; set; }
        public int ExitCodeValue { get; set; }
        public int GracefulCalls { get; private set; }
        public int KillCalls { get; private set; }

        public int? ExitCode => Alive ? null : ExitCodeValue;

        public bool Alive { get; set; } = true;

        public void RequestGracefulStop()
        {
            GracefulCalls++;
            if (ExitOnGraceful)
            {
                Alive = false;
            }
        }

        public void Kill()
        {
            KillCalls++;
            Alive = false;
        }

        public int? WaitExited(double timeoutSeconds) => ExitCode;
    }

    /// <summary>Scripted pid set: alive while present, dead when removed.</summary>
    public sealed class FakeLiveness : IProcessLivenessProbe
    {
        public HashSet<int> AlivePids { get; } = [];

        public bool IsAlive(int pid) => AlivePids.Contains(pid);
    }

    /// <summary>Monotonic clock the virtual sleeper advances (virtual time).</summary>
    public sealed class FakeClock : IStopwatchClock
    {
        public double MonotonicSeconds { get; set; } = 1000.0;
    }

    public sealed class VirtualSleeper : ISleeper
    {
        private readonly FakeClock _clock;
        public List<double> Slept { get; } = [];

        public VirtualSleeper(FakeClock clock) => _clock = clock;

        public void SleepSeconds(double seconds)
        {
            Slept.Add(seconds);
            _clock.MonotonicSeconds += seconds;
        }
    }

    /// <summary>
    /// Captures the log records for assertions. The template and its
    /// arguments are captured unrendered — the structured payload is
    /// what tests assert on (the same discipline the host's adapter
    /// forwards), so <see cref="Rendered"/> stands in for the message
    /// a downstream logger would produce.
    /// </summary>
    public sealed class FakeLog : ILog
    {
        public List<(string Level, string Message)> Records { get; } = [];

        public void Debug(string messageTemplate, params object?[] args) =>
            Records.Add(("debug", Rendered(messageTemplate, args)));

        public void Debug(Exception error, string messageTemplate, params object?[] args) =>
            Records.Add(("debug", Rendered(messageTemplate, args)));

        public void Warning(string messageTemplate, params object?[] args) =>
            Records.Add(("warning", Rendered(messageTemplate, args)));

        public void Warning(Exception error, string messageTemplate, params object?[] args) =>
            Records.Add(("warning", Rendered(messageTemplate, args)));

        public bool HasWarningContaining(string fragment) =>
            Records.Any(r => r.Level == "warning" && r.Message.Contains(fragment));

        /// <summary>Template with the named placeholders replaced by their arguments (the .NET renderer's result).</summary>
        private static string Rendered(string messageTemplate, object?[] args)
        {
            var rendered = messageTemplate;
            for (var i = 0; i < args.Length; i++)
            {
                rendered = rendered.Replace("{" + i + "}", args[i]?.ToString() ?? "null");
            }

            // Named placeholders: the convention's arguments are
            // positional, so match them in order — the first unfilled
            // "{Name}" takes the next argument.
            foreach (var arg in args)
            {
                var hole = rendered.IndexOf('{');
                if (hole < 0)
                {
                    break;
                }

                var closing = rendered.IndexOf('}', hole);
                if (closing < 0)
                {
                    break;
                }

                rendered = string.Concat(rendered[..hole],
                    arg?.ToString() ?? "null", rendered[(closing + 1)..]);
            }

            return rendered;
        }
    }

    /// <summary>Fixed interpreter value the tests inject (argv[0]).</summary>
    public sealed class FixedInterpreter : IInterpreterResolver
    {
        private readonly string _interpreter;

        public FixedInterpreter(string interpreter = "python") => _interpreter = interpreter;

        public string Resolve() => _interpreter;
    }

    /// <summary>
    /// Wires a supervisor over the fakes with the standard fixture
    /// wiring: default server dir, data dir, bound address, and a
    /// fixed interpreter (the resolver seam — the builder never
    /// pokes the environment itself).
    /// </summary>
    public static InstanceSupervisor Supervisor(
        FakeSpawner spawner, FakeLiveness liveness, FakeClock clock, FakeLog log,
        string dataDir, string defaultServerDirectory = "C:/checkout/src/ralphman",
        string? controlPlaneBase = "http://127.0.0.1:8100",
        IInterpreterResolver? interpreter = null) =>
        new(spawner, liveness, clock, new VirtualSleeper(clock), log,
            interpreter ?? new FixedInterpreter())
        {
            DataDir = dataDir,
            DefaultServerDirectory = defaultServerDirectory,
            ControlPlaneBase = controlPlaneBase,
        };

    /// <summary>Builds one fake process that reports alive at a pid.</summary>
    public static SupervisedProcess AliveProcess(FakeLiveness liveness, int pid = 4242,
        bool exitOnGraceful = false)
    {
        var process = new FakeProcess { Pid = pid, ExitOnGraceful = exitOnGraceful };
        liveness.AlivePids.Add(pid);
        return new SupervisedProcess(pid, process);
    }

    /// <summary>
    /// The supervisor fixture under its standard wiring: fakes, a
    /// temp data dir (the fixture builder owns it — dispose removes
    /// it), the repo's real server.py directory (so the derived argv
    /// resolves exactly as in production), and the bound address.
    /// Named CreateSupervisor: a static member may not share its
    /// enclosing type's name (C# member lookup).
    /// </summary>
    public static SupervisorFixture CreateSupervisor(
        string? controlPlaneBase = "http://127.0.0.1:8100",
        IInterpreterResolver? interpreter = null) =>
        new(TempDataDirFixture.Create(), controlPlaneBase, interpreter);

    /// <summary>Builder result for <see cref="SupervisorFixture"/>: the
    /// wired supervisor over its fakes; dispose removes the temp dir. The
    /// interpreter defaults to a fixed value; pass a resolver to override.</summary>
    public sealed class SupervisorFixture : IDisposable
    {
        public SupervisorFixture(TempDataDirFixture dataDir, string? controlPlaneBase,
            IInterpreterResolver? interpreter = null)
        {
            DataDir = dataDir;
            Spawner = new FakeSpawner();
            Liveness = new FakeLiveness();
            Clock = new FakeClock();
            Log = new FakeLog();
            Interpreter = interpreter ?? new FixedInterpreter();
            Supervisor = Supervisor(Spawner, Liveness, Clock, Log, dataDir.DataDir,
                defaultServerDirectory: RepoServerDirectory(),
                controlPlaneBase: controlPlaneBase,
                interpreter: Interpreter);
        }

        public TempDataDirFixture DataDir { get; }

        public FakeSpawner Spawner { get; }

        public FakeLiveness Liveness { get; }

        public FakeClock Clock { get; }

        public FakeLog Log { get; }

        public IInterpreterResolver Interpreter { get; }

        public InstanceSupervisor Supervisor { get; }

        /// <summary>An entry-shaped factory over the fixture's defaults
        /// (the "alpha" entry supervision asserts on).</summary>
        public WorkspaceEntry Entry(
            string distDir = "", string launchCommand = "", long port = 8123) =>
            SupervisionFakes.Entry(
                distDir: distDir, launchCommand: launchCommand, port: port);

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

    public static string TimestampLine(string message) =>
        $"[{DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss", CultureInfo.InvariantCulture)}] {message}";
}
