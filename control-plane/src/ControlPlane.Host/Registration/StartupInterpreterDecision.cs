using ControlPlane.Application.Supervision;
using ControlPlane.Infrastructure.Supervision;

namespace ControlPlane.Host.Registration;

/// <summary>
/// The one-time startup decision log for interpreter resolution:
/// the host logs which interpreter the plane launches workspaces
/// with, and which step of the resolution order picked it (the
/// <c>RALPHMAN_PYTHON</c> override, a venv discovered from the host's
/// install context, or the bare <c>python</c> last resort). Without
/// this record the choice is invisible — diagnosing a stub-machine
/// launch took log forensics. The decision fires once, at host
/// composition, never on every launch.
/// </summary>
internal sealed class StartupInterpreterDecision : IInterpreterResolver
{
    private readonly CachedInterpreterResolver _inner;
    private readonly ILog _log;

    public StartupInterpreterDecision(CachedInterpreterResolver inner, ILog log)
    {
        _inner = inner;
        _log = log;

        // The decision fires once, at composition: the host composes
        // this resolver exactly once per process, so resolving here
        // (and caching through the wrapped resolver) makes the log
        // exactly the startup record — never per-launch.
        Report(_inner.ResolveDetailed());
    }

    public string Resolve() => _inner.Resolve();

    public InterpreterResolution ResolveDetailed() => _inner.ResolveDetailed();

    private void Report(InterpreterResolution resolution)
    {
        _log.Information(
            "Workspace interpreter resolved to '{Interpreter}' via {Source}"
            + " (order: {Override} override, discovered venv, bare "
            + "python last resort).",
            resolution.Value, resolution.Source,
            EnvPythonInterpreterResolver.OverrideVariable);
        if (resolution.IsBareName)
        {
            // The bare name on a stub machine forks into an
            // untracked process — the launch would track a dead
            // stub pid. The plane cannot fix that here (no real
            // interpreter was discoverable), so it says so loudly.
            _log.Warning(
                "No real Python interpreter was discoverable; launching"
                + " with the bare '{Interpreter}' PATH name, which on a"
                + " launcher-stub machine tracks a stub pid, not the"
                + " serving pid. Set {Override} to a real interpreter to"
                + " make the launch deterministic.",
                resolution.Value, EnvPythonInterpreterResolver.OverrideVariable);
        }
    }
}