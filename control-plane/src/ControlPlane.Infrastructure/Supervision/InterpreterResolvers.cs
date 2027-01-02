using ControlPlane.Application.Supervision;

namespace ControlPlane.Infrastructure.Supervision;

/// <summary>
/// Which resolution step picked the interpreter. Reported by the
/// startup decision log so an operator can tell — from the log alone
/// — whether the plane launched on the override, a discovered venv,
/// or the last resort.
/// </summary>
public enum InterpreterSource
{
    /// <summary>Resolved from the environment override.</summary>
    Override,

    /// <summary>Discovered from the host's own install context.</summary>
    Discovered,

    /// <summary>The bare last-resort name: nothing real resolved.</summary>
    Fallback,

    /// <summary>
    /// Not determined at this call: an already-cached hit reports the
    /// step shape only (real file path vs. bare name), not which of
    /// the file-based steps picked it.
    /// </summary>
    Cached,
}

/// <summary>
/// The result of one resolution: the interpreter value plus the step
/// that picked it (for the startup decision log).
/// </summary>
public sealed record InterpreterResolution(string Value, InterpreterSource Source)
{
    /// <summary>True when the value is a bare PATH name, not a real file path.</summary>
    public bool IsBareName => Value == EnvPythonInterpreterResolver.FallbackInterpreter;
}

/// <summary>
/// Resolves the interpreter that launches workspace servers.
/// Resolution order (parity with the Python plane's
/// <c>resolve_python_interpreter</c>):
///
/// 1. the <c>RALPHMAN_PYTHON</c> environment override when it points
///    at a real file (the escape hatch);
/// 2. a real interpreter discovered from the host's own install
///    context — the self-heal step: the distribution layout puts the
///    venv python at <c>&lt;dist&gt;\.venv\Scripts\python.exe</c> with
///    the host under <c>&lt;dist&gt;\control-plane\</c>, so the venv is
///    found by walking up from the host directory (the same
///    walk-up shape <c>Program.cs</c> uses for the static root); in a
///    plain checkout with no venv nearby this step finds nothing and
///    simply degrades to the next step;
/// 3. the bare <c>python</c> PATH name as the last resort. On a stub
///    machine the stub forks into an untracked process, which is why
///    the discovery step exists — the last resort is only ever
///    reached when no real interpreter is discoverable.
///
/// Deliberately NOT a shelled-out probe of <c>python -c
/// "import sys; print(sys.executable)"</c>: on a stub machine that
/// itself spawns the stub and adds a process. File-system discovery
/// plus the documented resolution order is the agreed shape.
///
/// The environment is read on every call — the caching rule lives in
/// <see cref="CachedInterpreterResolver"/>.
/// </summary>
public sealed class EnvPythonInterpreterResolver : IInterpreterResolver
{
    /// <summary>The environment override (parity with the Python plane).</summary>
    public const string OverrideVariable = "RALPHMAN_PYTHON";

    /// <summary>The last-resort interpreter name when nothing resolves.</summary>
    public const string FallbackInterpreter = "python";

    /// <summary>How far up from the host directory the venv search walks (0 = the host directory itself, checked first).</summary>
    private const int MaxUpwardWalk = 2;


    /// <summary>The venv directory names the search recognizes.</summary>
    private static readonly string[] VenvDirectoryNames = [".venv", "venv"];

    /// <summary>
    /// The host directory the venv discovery starts from —
    /// <see cref="AppContext.BaseDirectory"/> in production. A seam so
    /// tests can point the discovery at a fabricated install layout
    /// without touching the real one.
    /// </summary>
    public Func<string> HostDirectoryProvider { get; init; } =
        () => AppContext.BaseDirectory;

    public string Resolve() => ResolveDetailed().Value;

    /// <summary>Resolve, reporting which step picked the value.</summary>
    public InterpreterResolution ResolveDetailed()
    {
        var overridePath = (Environment.GetEnvironmentVariable(OverrideVariable)
            ?? string.Empty).Trim();
        if (overridePath.Length > 0 && File.Exists(overridePath))
        {
            return new InterpreterResolution(overridePath, InterpreterSource.Override);
        }

        var discovered = DiscoverVenvInterpreter();
        if (discovered is not null)
        {
            return new InterpreterResolution(discovered, InterpreterSource.Discovered);
        }

        return new InterpreterResolution(FallbackInterpreter, InterpreterSource.Fallback);
    }

    /// <summary>
    /// The self-heal step: the venv python relative to the host's
    /// install context, or null when no venv is discoverable (a plain
    /// checkout — the step degrades silently to the last resort).
    /// </summary>
    private string? DiscoverVenvInterpreter()
    {
        var start = HostDirectoryProvider();
        if (string.IsNullOrEmpty(start))
        {
            return null;
        }

        // The walk-up starts at the host directory itself and checks
        // its parent (the dist layout puts the venv one level up);
        // a plain checkout finds no venv within that reach.
        var directory = new DirectoryInfo(start);
        for (var depth = 0; directory is not null && depth <= MaxUpwardWalk; depth++)
        {
            foreach (var venv in VenvDirectoryNames)
            {
                var candidate = FindInterpreterIn(directory.FullName, venv);
                if (candidate is not null)
                {
                    return candidate;
                }
            }

            directory = directory.Parent;
        }

        return null;
    }

    private static string? FindInterpreterIn(string directory, string venvName)
    {
        var venvPath = Path.Combine(directory, venvName);
        if (!Directory.Exists(venvPath))
        {
            return null;
        }

        // Windows venvs keep the launcher under Scripts\, POSIX venvs
        // under bin\; both shapes are checked so the discovery works
        // on either host.
        foreach (var scripts in new[] { "Scripts", "bin" })
        {
            foreach (var launcher in new[] { "python.exe", "python" })
            {
                var candidate = Path.Combine(venvPath, scripts, launcher);
                if (File.Exists(candidate))
                {
                    return candidate;
                }
            }
        }

        return null;
    }
}

/// <summary>
/// Caches the resolution for the host process lifetime: the host is
/// long-lived and interpreter resolution is startup work, so the
/// environment is read at most once. A cached resolution that later
/// fails the file-exists check re-resolves ONCE (the re-resolve is
/// itself the recovery, so it stays silent); when the fallback is
/// missing too, a one-time warning through <see cref="ILog"/> names
/// the vanished cached path and the value settles on <c>python</c>.
/// </summary>
public sealed class CachedInterpreterResolver : IInterpreterResolver
{
    private readonly ILog _log;
    private readonly EnvPythonInterpreterResolver _inner;
    private readonly object _lock = new();
    private string? _cached;
    private bool _retried;

    public CachedInterpreterResolver(ILog log)
        : this(log, null)
    {
    }

    /// <param name="log">The decision/fallback log seam.</param>
    /// <param name="hostDirectoryProvider">
    /// Seam for the venv discovery's start directory; null means
    /// the production default (<see cref="AppContext.BaseDirectory"/>).
    /// </param>
    public CachedInterpreterResolver(ILog log, Func<string>? hostDirectoryProvider)
    {
        _log = log;
        _inner = hostDirectoryProvider is null
            ? new EnvPythonInterpreterResolver()
            : new EnvPythonInterpreterResolver { HostDirectoryProvider = hostDirectoryProvider };
    }

    public string Resolve()
    {
        var resolution = ResolveDetailed();
        return resolution.Value;
    }

    /// <summary>
    /// The cached resolution plus the step that picked it (the step
    /// is reported on every call; the resolution itself happens at
    /// most once per host process).
    /// </summary>
    public InterpreterResolution ResolveDetailed()
    {
        lock (_lock)
        {
            if (_cached is not null && File.Exists(_cached))
            {
                return SourceFor(_cached);
            }

            if (_cached is not null)
            {
                // The cached path vanished: re-resolve once, then
                // settle on the fallback so a delete loop cannot spin.
                if (_retried)
                {
                    _log.Warning(
                        "Cached interpreter '{Interpreter}' is missing; "
                        + "falling back to '{Fallback}'.",
                        _cached, EnvPythonInterpreterResolver.FallbackInterpreter);
                    _cached = EnvPythonInterpreterResolver.FallbackInterpreter;
                    return new InterpreterResolution(
                        _cached, InterpreterSource.Fallback);
                }

                _retried = true;
            }

            var resolution = _inner.ResolveDetailed();
            _cached = resolution.Value;
            return resolution;
        }
    }

    /// <summary>
    /// The source for an already-cached hit: re-deriving it from the
    /// current environment would be wrong (the cache is authoritative
    /// for the process lifetime), so the value is classified by shape
    /// — a real file path was chosen by the override or the discovery
    /// step (the cache does not distinguish them), the bare name is
    /// the last resort.
    /// </summary>
    private static InterpreterResolution SourceFor(string cached)
        => cached == EnvPythonInterpreterResolver.FallbackInterpreter
            ? new InterpreterResolution(cached, InterpreterSource.Fallback)
            : new InterpreterResolution(cached, InterpreterSource.Cached);
}