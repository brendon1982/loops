namespace ControlPlane.Application.Supervision;

/// <summary>
/// The one place a workspace instance process is spawned. Production
/// uses the detached <c>Process</c> adapter in Infrastructure; unit
/// tests inject fakes and never boot a real server (the same seam the
/// Python launch manager injects). Implementations return
/// <see cref="SupervisedProcess"/>; a spawn failure surfaces as an
/// exception — never as a half-launched instance.
/// </summary>
public interface IProcessSpawner
{
    SupervisedProcess Spawn(IReadOnlyList<string> argv);
}

/// <summary>
/// The read-only pid-liveness probe. Production is the OS probe
/// (OpenProcess-based on Windows — never a signal-0 probe, which on
/// Windows is a console Ctrl-C broadcast, not an existence check; see
/// docs/windows-os-kill-pitfall.md). A probe that cannot decide stays
/// on the "alive" side: the verdict must never claim a death that
/// cannot be confirmed.
/// </summary>
public interface IProcessLivenessProbe
{
    bool IsAlive(int pid);
}

/// <summary>
/// The monotonic time seam for the graceful-stop grace period (the
/// shape the Python manager's clock injection uses).
/// </summary>
public interface IStopwatchClock
{
    double MonotonicSeconds { get; }
}

/// <summary>
/// The sleep seam the grace-poll loop goes through, async with
/// cancellation: production is <c>Task.Delay</c> (never
/// <c>Thread.Sleep</c>), so a shutdown token flows into the wait.
/// Tests advance a fake clock here so the grace boundary is
/// deterministic without real waiting — the async shape changes
/// nothing about that behavior.
/// </summary>
public interface ISleeper
{
    Task SleepSeconds(double seconds, CancellationToken cancellationToken = default);
}

/// <summary>
/// The minimal process surface the supervision manager uses — the
/// C# shape of the <c>subprocess.Popen</c> surface the Python manager
/// relies on. <see cref="WaitExited"/> mirrors <c>wait(timeout)</c>:
/// it returns the exit code once the process has exited, or
/// <c>null</c> while it has not within <paramref name="timeout"/>.
/// </summary>
public interface ISupervisedProcess
{
    int Pid { get; }

    /// <summary>
    /// Graceful stop request. NOTE: on Windows .NET
    /// <c>Process.Kill(true)</c> and Python's <c>terminate()</c> are
    /// both hard kills — a documented, accepted asymmetry; do not
    /// "improve" it. Parity first.
    /// </summary>
    void RequestGracefulStop();

    /// <summary>Fallback hard kill after the grace period expired.</summary>
    void Kill();

    /// <summary>
    /// Waits up to <paramref name="timeoutSeconds"/> for exit; returns
    /// the exit code, or <c>null</c> when still running at the timeout.
    /// </summary>
    int? WaitExited(double timeoutSeconds);

    /// <summary>The exit code if already exited, else <c>null</c>.</summary>
    int? ExitCode { get; }
}

/// <summary>
/// The interpreter that launches workspace servers. The derived
/// command must spawn the REAL interpreter, never the bare
/// <c>python</c> PATH name: on a machine whose PATH <c>python</c> is a
/// launcher stub (e.g. the Microsoft Store / Python Manager stub),
/// the stub forks into a different process that then exits, so the
/// pid the plane tracks is a dead stub while the server runs under a
/// pid the plane never saw. Production resolves the environment
/// override once and caches it; tests inject a fixed value.
/// </summary>
public interface IInterpreterResolver
{
    /// <summary>
    /// The interpreter path (or <c>"python"</c> as the last resort).
    /// </summary>
    string Resolve();
}

/// <summary>
/// The one spawned instance process the manager tracks per entry:
/// the process surface plus its pid.
/// </summary>
public sealed record SupervisedProcess(int Pid, ISupervisedProcess Process);
