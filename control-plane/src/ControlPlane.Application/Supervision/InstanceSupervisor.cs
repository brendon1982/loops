using ControlPlane.Application.Workspaces;

namespace ControlPlane.Application.Supervision;

/// <summary>
/// Instance supervision: launches, reports, and stops one workspace
/// server process per registry entry (the C# twin of the Python
/// <c>LaunchManager</c> in <c>registry/launch.py</c>).
///
/// The supervisor holds NO persistent state of its own: running-ness
/// is derived from the pid-liveness probe, so a control-plane restart
/// correctly reports externally started instances as unmanaged rather
/// than adopting them. Every boundary is a port — spawner, liveness
/// probe, clock/sleeper — so unit tests inject fakes and never boot a
/// real server.
///
/// Each instance is launched detached (its own process group / new
/// session) so killing the control plane cannot orphan the instance
/// tree and stopping one instance cannot signal its siblings.
/// </summary>
public sealed class InstanceSupervisor : IInstanceRunningProbe
{
    /// <summary>
    /// Grace period (seconds) between the graceful stop request and
    /// the fallback process kill (the Python <c>STOP_GRACE_SECONDS</c>).
    /// </summary>
    public const double StopGraceSeconds = 10.0;

    /// <summary>
    /// How often (seconds) the graceful-stop waiter checks for exit
    /// (the Python <c>_STOP_POLL_SECONDS</c>).
    /// </summary>
    public const double StopPollSeconds = 0.1;

    private readonly IProcessSpawner _spawner;
    private readonly IProcessLivenessProbe _liveness;
    private readonly IStopwatchClock _clock;
    private readonly ISleeper _sleeper;
    private readonly ILog _log;
    private readonly IInterpreterResolver _interpreter;
    private readonly object _lock = new();

    // entry id -> spawned handle (started, not necessarily alive;
    // liveness is always re-probed). Not persistent state: lost on
    // control-plane restart by design.
    private readonly Dictionary<string, SupervisedProcess> _procs = new();

    public InstanceSupervisor(
        IProcessSpawner spawner,
        IProcessLivenessProbe liveness,
        IStopwatchClock clock,
        ISleeper sleeper,
        ILog log,
        IInterpreterResolver interpreter)
    {
        _spawner = spawner;
        _liveness = liveness;
        _clock = clock;
        _sleeper = sleeper;
        _log = log;
        _interpreter = interpreter;
    }

    /// <summary>
    /// The control plane's bound address base (e.g.
    /// <c>http://127.0.0.1:8100</c>) or <c>null</c> when unknown — the
    /// base of every launched instance's <c>--control-plane-url</c>.
    /// Both halves are known at composition time and cannot change
    /// between construction and the first launch.
    /// </summary>
    public string? ControlPlaneBase { get; set; }

    /// <summary>
    /// The directory holding the control plane checkout's server.py
    /// (used when an entry declares no dist location).
    /// </summary>
    public string DefaultServerDirectory { get; set; } = string.Empty;

    /// <summary>
    /// The control plane's data dir: launcher logs land in it
    /// (<c>&lt;entry-name&gt;-launch.log</c>), never inside a
    /// workspace's data location.
    /// </summary>
    public string DataDir { get; set; } = string.Empty;

    /// <summary>
    /// Test-only seam (the contract suite sets it via the
    /// <c>CONTROL_PLANE_STUB_SPAWN</c> environment variable so a
    /// harmless stub stands in for the workspace server). When set, it
    /// replaces the spawn for every entry: the derived argv is passed
    /// through unchanged (so the argv-derivation contract is exercised)
    /// but the stub executable is spawned instead of python/server.py.
    /// Always null in production — the host only assigns it under the
    /// env gate.
    /// </summary>
    public IProcessSpawner? TestSpawnOverride { get; set; }

    /// <summary>
    /// Test-only seam: a spawn replacement for the pid-parity contract
    /// test (a real interpreter running a listening stub — the derived
    /// argv's port is preserved so the stub binds the entry's port).
    /// Returns null for spawns the seam does not claim (other ports,
    /// served by the ordinary stub seam), which fall through to
    /// <see cref="TestSpawnOverride"/> then the production spawner.
    /// Always null in production — only the test fixture assigns it.
    /// </summary>
    public Func<IReadOnlyList<string>, SupervisedProcess?>? TestSpawn { get; set; }

    /// <summary>
    /// Launches the instance for one registry entry; returns its
    /// status. Refuses a double launch of a running instance
    /// (<see cref="InstanceAlreadyRunningError"/>); a spawn failure
    /// surfaces as the spawner's exception. A declared
    /// <c>launch_command</c> is warned about and ignored — the derived
    /// command is used regardless.
    /// </summary>
    public InstanceStatus Launch(WorkspaceEntry entry)
    {
        lock (_lock)
        {
            var running = RunningProc(entry.Id);
            if (running is not null)
            {
                throw new InstanceAlreadyRunningError(
                    $"Instance '{entry.Name}' is already running (pid {running.Pid}).");
            }

            if (!string.IsNullOrWhiteSpace(entry.LaunchCommand))
            {
                // The settled divergence: the field is stored for
                // schema parity but never acted on. Silence would
                // make the ignored field look honored.
                _log.Warning(
                    "Entry '{WorkspaceName}' declares launch_command; "
                    + "ignored by the C# control plane (the derived "
                    + "command is used).", entry.Name);
            }

            var argv = DerivedArgv(entry);
            AppendLaunchLog(entry, $"launching: {string.Join(' ', argv)}");
            var spawned = TestSpawn?.Invoke(argv)
                ?? (TestSpawnOverride ?? _spawner).Spawn(argv);
            _procs[entry.Id] = spawned;
            // The pid evidence carries the "launching:" prefix too, the
            // shape the Python plane records (parity: the launcher-log
            // evidence lines are byte-identical between planes).
            AppendLaunchLog(entry, $"launching: pid={spawned.Pid}");
        }

        return Status(entry);
    }

    /// <summary>
    /// Stops the instance for one registry entry; returns its status.
    /// Graceful request first, fallback kill after the grace period
    /// (<see cref="StopGraceSeconds"/>). A no-op when not running. On
    /// Windows .NET the graceful request is a hard kill — the
    /// documented, accepted asymmetry versus Python's SIGTERM-style
    /// terminate; parity first. The exit line completes the
    /// launch/exit evidence pair on every path. The grace wait is
    /// async with <paramref name="cancellationToken"/>: an
    /// already-cancelled token is honored without waiting (the stop
    /// itself still completes — teardown must never raise).
    /// </summary>
    public async Task<InstanceStatus> StopAsync(WorkspaceEntry entry,
        double graceSeconds = StopGraceSeconds,
        CancellationToken cancellationToken = default)
    {
        SupervisedProcess? proc;
        lock (_lock)
        {
            proc = RunningProc(entry.Id);
            if (proc is null)
            {
                _procs.Remove(entry.Id);
            }
        }

        if (proc is null)
        {
            return Status(entry);
        }

        AppendStopLog(entry, $"stop requested (pid={proc.Pid})");
        var exitCode = await GracefulStop(proc.Process, proc.Pid, graceSeconds, cancellationToken)
            .ConfigureAwait(false);
        AppendLaunchLog(entry,
            $"server exited with code {exitCode?.ToString(System.Globalization.CultureInfo.InvariantCulture) ?? "?"}");

        lock (_lock)
        {
            _procs.Remove(entry.Id);
        }

        return Status(entry);
    }

    /// <summary>
    /// One entry's status summary. <c>running</c> reflects the pid
    /// liveness probe; <c>managed</c> says whether THIS control plane
    /// launched (or still holds a handle for) the instance — an
    /// externally started server on the entry's port is never
    /// adopted. Dead handles are reaped as a side effect.
    /// </summary>
    public InstanceStatus Status(WorkspaceEntry entry)
    {
        lock (_lock)
        {
            var proc = RunningProc(entry.Id);
            var managed = proc is not null;
            var pid = proc?.Pid;
            var running = managed && pid is not null && _liveness.IsAlive(pid.Value);
            if (!running)
            {
                _procs.Remove(entry.Id);
            }

            return new InstanceStatus(
                entry.Id,
                entry.Name,
                running ? "running" : "stopped",
                managed && running,
                running ? pid : null,
                entry.Port,
                null);
        }
    }

    /// <summary>The status of every supplied registry entry, in order.</summary>
    public IReadOnlyList<InstanceStatus> Statuses(IReadOnlyList<WorkspaceEntry> entries) =>
        entries.Select(Status).ToList();

    /// <summary>
    /// Whether the entry's instance is running under this control
    /// plane (the delete-refusal probe). Only instances THIS control
    /// plane launched can report as running: the refusal guards "do
    /// not forget a workspace this control plane is serving", not
    /// externally started servers.
    /// </summary>
    public bool IsRunning(string entryId)
    {
        lock (_lock)
        {
            var proc = RunningProc(entryId);
            return proc is not null;
        }
    }

    /// <summary>
    /// Stops every running managed instance (control-plane teardown).
    /// Best-effort: a failed stop is logged and never blocks the
    /// remaining stops nor the caller's shutdown itself. Each stop is
    /// bounded by the standard grace period; the token (host shutdown
    /// token) is flowed into the grace waits.
    /// </summary>
    public async Task ShutdownAsync(IEnumerable<WorkspaceEntry> entries,
        CancellationToken cancellationToken = default)
    {
        foreach (var entry in entries)
        {
            try
            {
                await StopAsync(entry,
                    cancellationToken: cancellationToken).ConfigureAwait(false);
            }
            catch (Exception exc)
            {
                _log.Warning(exc, "Stopping instance '{WorkspaceName}' during shutdown failed",
                    entry.Name);
            }
        }
    }

    // -- internals ----------------------------------------------------------

    private IReadOnlyList<string> DerivedArgv(WorkspaceEntry entry) =>
        LaunchCommandBuilder.Build(
            entry.Id,
            entry.WorkspaceDirectory,
            entry.DataDir,
            entry.Port,
            LaunchCommandBuilder.ResolveServerDirectory(entry.DistDir, DefaultServerDirectory),
            _interpreter.Resolve(),
            ControlPlaneBase);

    private SupervisedProcess? RunningProc(string entryId)
    {
        // Caller holds the lock. Reaps dead handles as a side effect:
        // a process the liveness probe reports gone is dropped from
        // the managed set.
        if (!_procs.TryGetValue(entryId, out var proc))
        {
            return null;
        }

        if (!_liveness.IsAlive(proc.Pid))
        {
            _log.Debug("Instance '{WorkspaceId}' (pid={Pid}) died externally; reaping",
                entryId, proc.Pid);
            _procs.Remove(entryId);
            return null;
        }

        return proc;
    }

    /// <summary>
    /// Asks the process to stop, waits out the grace period, then
    /// kills. The waits go through the async sleeper (Task.Delay in
    /// production) so a cancellation token flows into the poll loop;
    /// the process kill/terminate calls themselves stay synchronous
    /// (process operations are sync in .NET). Returns the exit code
    /// the process carries once it is gone (the graceful path's
    /// recorded exit code), or <c>null</c> when unknown.
    /// </summary>
    private async Task<int?> GracefulStop(ISupervisedProcess proc, int pid,
        double graceSeconds, CancellationToken cancellationToken)
    {
        try
        {
            proc.RequestGracefulStop();
        }
        catch (Exception exc)
        {
            _log.Warning(exc, "Graceful stop request failed for pid={Pid}", pid);
        }

        var deadline = _clock.MonotonicSeconds + graceSeconds;
        while (true)
        {
            cancellationToken.ThrowIfCancellationRequested();

            var code = TryProbeExitCode(proc, pid);
            if (code is not null)
            {
                return code;
            }

            if (_clock.MonotonicSeconds >= deadline)
            {
                // Grace expired with the process still up: fallback kill.
                _log.Warning("Instance pid={Pid} did not stop within "
                    + "{GraceSeconds}s; killing",
                    pid, graceSeconds.ToString("0.0",
                        System.Globalization.CultureInfo.InvariantCulture));
                try
                {
                    proc.Kill();
                    proc.WaitExited(StopPollSeconds);
                }
                catch (Exception exc)
                {
                    _log.Warning(exc, "Fallback kill failed for pid={Pid}", pid);
                }

                return proc.ExitCode;
            }

            await _sleeper.SleepSeconds(StopPollSeconds, cancellationToken)
                .ConfigureAwait(false);
        }
    }

    /// <summary>
    /// One probe for "has the process exited, and with what code?":
    /// the bounded wait answers with the exit code once it is gone;
    /// a process surface without timeout support falls back to the
    /// raw exit-code probe. Returns <c>null</c> only while the
    /// process is still up (the loop's "keep waiting" signal).
    /// </summary>
    private int? TryProbeExitCode(ISupervisedProcess proc, int pid)
    {
        try
        {
            return proc.WaitExited(StopPollSeconds);
        }
        catch (Exception exc)
        {
            _log.Debug(exc, "Wait for pid={Pid} failed; probing exit code", pid);
            return proc.ExitCode;
        }
    }

    private void AppendLaunchLog(WorkspaceEntry entry, string message) =>
        AppendLog(entry.Name, message);

    private void AppendStopLog(WorkspaceEntry entry, string message) =>
        AppendLog(entry.Name, message);

    private void AppendLog(string entryName, string message)
    {
        // Best-effort by design: a launcher log that cannot be written
        // must never take down a launch or stop, but the failure is
        // logged so the loss is diagnosable. Line format is the exact
        // Python evidence taxonomy: "[yyyy-MM-dd HH:mm:ss] <message>".
        try
        {
            var path = Path.Combine(DataDir, $"{entryName}-launch.log");
            var directory = Path.GetDirectoryName(path);
            if (!string.IsNullOrEmpty(directory))
            {
                Directory.CreateDirectory(directory);
            }

            File.AppendAllText(path,
                $"[{DateTime.Now:yyyy-MM-dd HH:mm:ss}] {message}{Environment.NewLine}");
        }
        catch (Exception exc) when (exc is IOException || exc is UnauthorizedAccessException)
        {
            _log.Debug(exc, "Launcher log write failed for '{WorkspaceName}'", entryName);
        }
    }
}
