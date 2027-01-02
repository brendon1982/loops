using ControlPlane.Application.Supervision;
using ControlPlane.Infrastructure.Supervision;
using ControlPlane.Kernel.TestHarnesses.Fixtures;

namespace ControlPlane.Kernel.TestHarnesses;

/// <summary>
/// The supervision fake types every supervision test injects: a fake
/// spawner (records argv, never boots a real process), a fake
/// liveness probe (scripted pid set), a fake monotonic clock with a
/// virtual sleeper, and a capturing log. No real process is ever
/// spawned in unit tests. The wiring that owns and composes these
/// lives in <see cref="Fixtures.SupervisorFixture"/>.
/// </summary>
public static class SupervisionFakes
{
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

    /// <summary>
    /// Monotonic clock the virtual sleeper advances (virtual time).
    /// Tests never poke raw fields: they advance with
    /// natural-language methods (<see cref="Advance"/>).
    /// </summary>
    public sealed class FakeClock : IStopwatchClock
    {
        private double _monotonicSeconds = 1000.0;

        public double MonotonicSeconds => _monotonicSeconds;

        /// <summary>Advance the monotonic clock by an interval.</summary>
        public void Advance(TimeSpan delta) => _monotonicSeconds += delta.TotalSeconds;
    }

    public sealed class VirtualSleeper : ISleeper
    {
        private readonly FakeClock _clock;
        public List<double> Slept { get; } = [];

        public VirtualSleeper(FakeClock clock) => _clock = clock;

        // Async shape (the port awaits Task.Delay in production); the
        // virtual-time advance is unchanged — no real waiting, ever.
        public Task SleepSeconds(double seconds, CancellationToken cancellationToken = default)
        {
            Slept.Add(seconds);
            _clock.Advance(TimeSpan.FromSeconds(seconds));
            return Task.CompletedTask;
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

        public void Information(string messageTemplate, params object?[] args) =>
            Records.Add(("information", Rendered(messageTemplate, args)));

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
        private readonly InterpreterResolution _resolution;

        public FixedInterpreter(string interpreter = "python") =>
            _resolution = new InterpreterResolution(interpreter,
                interpreter == EnvPythonInterpreterResolver.FallbackInterpreter
                    ? InterpreterSource.Fallback
                    : InterpreterSource.Override);

        public string Resolve() => _resolution.Value;

        public InterpreterResolution ResolveDetailed() => _resolution;
    }

    /// <summary>Builds one fake process that reports alive at a pid.</summary>
    public static SupervisedProcess AliveProcess(FakeLiveness liveness, int pid = 4242,
        bool exitOnGraceful = false)
    {
        var process = new FakeProcess { Pid = pid, ExitOnGraceful = exitOnGraceful };
        liveness.AlivePids.Add(pid);
        return new SupervisedProcess(pid, process);
    }
}