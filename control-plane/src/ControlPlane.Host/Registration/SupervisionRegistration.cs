using ControlPlane.Application.Peers;
using ControlPlane.Application.Supervision;
using ControlPlane.Application.Workspaces;
using ControlPlane.Host.Registration;
using ControlPlane.Infrastructure;
using ControlPlane.Infrastructure.Peers;
using ControlPlane.Infrastructure.Supervision;
using Microsoft.Extensions.DependencyInjection;

namespace Microsoft.Extensions.DependencyInjection;

/// <summary>
/// Registration for instance supervision and the peers back-channel:
/// the spawn-boundary adapters (the only external-process seam), the
/// liveness/stopwatch/sleeper ports, the supervisor itself, the in-memory
/// peers event bus, the peer-list use cases, and the drift check's
/// existence seam.
/// </summary>
public static class SupervisionRegistration
{
    /// <summary>
    /// Registers the supervision and peers services.
    /// </summary>
    /// <param name="services">The collection to register into.</param>
    /// <param name="controlPlaneBase">
    /// The bound address the launched instances get their
    /// <c>--control-plane-url</c> from.
    /// </param>
    /// <param name="serverDirectory">
    /// The control plane's own checkout, used as the server.py fallback
    /// for entries with no dist location.
    /// </param>
    /// <param name="dataDir">The resolved data-dir the instances get.</param>
    public static IServiceCollection AddSupervisionAndPeers(
        this IServiceCollection services,
        string controlPlaneBase,
        string serverDirectory,
        string dataDir)
    {

        // Host-only resolution of the test seam: the env var is read
        // here (the host alone); nothing in production ever sets it.
        var testSpawn = Environment.GetEnvironmentVariable("CONTROL_PLANE_STUB_SPAWN");

        // The pid-parity test seam: a listening stub under a REAL
        // interpreter, replacing the spawn for ports the seam claims
        // (the derived argv's --port is preserved). Production never
        // sets this. The port list narrows the seam to the parity
        // test's entries — an unscoped listener replacement would
        // hijack the shared fixture host's other supervision tests.
        var stubListener = Environment.GetEnvironmentVariable("CONTROL_PLANE_STUB_LISTENER");
        var stubListenerInterpreter =
            (Environment.GetEnvironmentVariable("CONTROL_PLANE_STUB_LISTENER_PYTHON") ?? string.Empty).Trim();
        var stubListenerPorts =
            (Environment.GetEnvironmentVariable("CONTROL_PLANE_STUB_LISTENER_PORTS") ?? string.Empty)
            .Split(',', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries);
        var stubListenerPortsSet =
            stubListenerPorts.ToHashSet(StringComparer.Ordinal);

        // The only spawn boundary is the spawner; the liveness probe,
        // clock, sleeper, and log are all ports so tests inject fakes.
        // The manager holds no persistent state — running-ness comes
        // from the pid probe, so a control-plane restart reports
        // externally started instances as unmanaged.
        services.AddSingleton<IProcessSpawner, DetachedProcessSpawner>();
        services.AddSingleton<IProcessLivenessProbe, PidLivenessProbe>();
        services.AddSingleton<IStopwatchClock, MonotonicStopwatchClock>();
        services.AddSingleton<ISleeper, TaskSleeper>();
        // The interpreter is resolved once per host process (the
        // host is long-lived; resolution is startup work): the
        // RALPHMAN_PYTHON override when it is a real file, else a
        // venv python discovered from the host's install context
        // (the dist layout's .venv), else the bare "python" last
        // resort. Spawning the resolved interpreter keeps the tracked
        // pid equal to the pid actually serving. The choice is logged
        // once at the first resolve (the startup decision log).
        services.AddSingleton<IInterpreterResolver>(
            sp => new StartupInterpreterDecision(
                new CachedInterpreterResolver(HostLog.Bind(sp)),
                HostLog.Bind(sp)));
        services.AddSingleton(sp => new InstanceSupervisor(
            sp.GetRequiredService<IProcessSpawner>(),
            sp.GetRequiredService<IProcessLivenessProbe>(),
            sp.GetRequiredService<IStopwatchClock>(),
            sp.GetRequiredService<ISleeper>(),
            HostLog.Bind(sp),
            sp.GetRequiredService<IInterpreterResolver>())
        {
            // The bound address and server directory are fixed at
            // composition time.
            ControlPlaneBase = controlPlaneBase,
            DefaultServerDirectory = serverDirectory,
            DataDir = dataDir,
            TestSpawnOverride = testSpawn is null
                ? null
                : new StubSpawnAdapter(testSpawn),
            TestSpawn = stubListener is null || stubListenerInterpreter.Length == 0
                ? null
                : argv =>
                {
                    var port = StubListenerSpawn.PortOf(argv);
                    if (stubListenerPorts.Length > 0 && !stubListenerPortsSet.Contains(port))
                    {
                        return null;
                    }

                    return StubListenerSpawn.Spawn(argv, stubListener, stubListenerInterpreter);
                },
        });

        // The peers back-channel: the in-memory bus (one channel per
        // workspace id), the peer-list use case, and the drift check's
        // existence seam.
        services.AddSingleton<IPeersEventStream>(sp => new PeersEventBus(HostLog.Bind(sp)));
        services.AddSingleton(sp => new PeersUseCases(
            sp.GetRequiredService<WorkspaceUseCases>(),
            sp.GetRequiredService<InstanceSupervisor>(),
            sp.GetRequiredService<IPeersEventStream>(),
            HostLog.Bind(sp)));
        services.AddSingleton<IDirectoryExists, SystemDirectoryExists>();

        return services;
    }
}