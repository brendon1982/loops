using ControlPlane.Application.Supervision;

namespace ControlPlane.Infrastructure.Supervision;

/// <summary>
/// Resolves the interpreter that launches workspace servers: the
/// <c>RALPHMAN_PYTHON</c> environment override when it points at a
/// real file, else the bare <c>python</c> PATH name (the last
/// resort). Environment is read on every call — the caching rule
/// lives in <see cref="CachedInterpreterResolver"/>.
///
/// Deliberately NOT a shelled-out probe of <c>python -c
/// "import sys; print(sys.executable)"</c>: on a stub machine that
/// itself spawns the stub and adds a process. The env override plus
/// a documented resolution order is the agreed shape.
/// </summary>
public sealed class EnvPythonInterpreterResolver : IInterpreterResolver
{
    /// <summary>The environment override (parity with the Python plane).</summary>
    public const string OverrideVariable = "RALPHMAN_PYTHON";

    /// <summary>The last-resort interpreter name when nothing resolves.</summary>
    public const string FallbackInterpreter = "python";

    public string Resolve()
    {
        var overridePath = (Environment.GetEnvironmentVariable(OverrideVariable)
            ?? string.Empty).Trim();
        if (overridePath.Length > 0 && File.Exists(overridePath))
        {
            return overridePath;
        }

        return FallbackInterpreter;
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
    private readonly object _lock = new();
    private string? _cached;
    private bool _retried;

    public CachedInterpreterResolver(ILog log) => _log = log;

    public string Resolve()
    {
        lock (_lock)
        {
            if (_cached is not null && File.Exists(_cached))
            {
                return _cached;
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
                    return _cached;
                }

                _retried = true;
            }

            _cached = new EnvPythonInterpreterResolver().Resolve();
            return _cached;
        }
    }
}