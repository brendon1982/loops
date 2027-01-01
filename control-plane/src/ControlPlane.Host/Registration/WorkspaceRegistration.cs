using ControlPlane.Application.Health;
using ControlPlane.Application.Peers;
using ControlPlane.Application.Supervision;
using ControlPlane.Application.Workspaces;
using ControlPlane.Host.Registration;
using ControlPlane.Infrastructure;
using ControlPlane.Infrastructure.Peers;
using ControlPlane.Infrastructure.Workspaces;
using HealthClock = ControlPlane.Application.Health.IClock;
using RegistryClock = ControlPlane.Application.Workspaces.IClock;

namespace Microsoft.Extensions.DependencyInjection;

/// <summary>
/// Registration for the workspace registry and its use cases: the
/// SQLite repository, the registry clocks/id generator seams, the
/// create-time defaults (app-data root and port probe), and the
/// workspace use cases themselves.
/// </summary>
public static class WorkspaceRegistration
{
    /// <summary>
    /// Registers the registry and workspace use cases.
    /// <paramref name="dataDir"/> is the resolved data-dir the registry
    /// database lives under.
    /// </summary>
    public static IServiceCollection AddWorkspaceRegistry(
        this IServiceCollection services, string dataDir)
    {
        services.AddSingleton<RegistryClock, UnixTimestampClock>();
        services.AddSingleton<IIdGenerator, GuidIdGenerator>();
        services.AddSingleton<IWorkspaceRepository>(
            _ => new SqliteWorkspaceRepository(dataDir));

        // The create-time defaults: the app-data root and the port probe
        // are seams (tests inject fakes); the resolved values flow
        // through the normal validation and are stored like any
        // explicit value.
        services.AddSingleton(sp => new WorkspaceDefaults(
            new PlatformAppDataRoot(), new LoopbackPortProbe(HostLog.Bind(sp))));
        services.AddSingleton(sp => new WorkspaceUseCases(
            sp.GetRequiredService<IWorkspaceRepository>(),
            sp.GetRequiredService<IIdGenerator>(),
            sp.GetRequiredService<RegistryClock>(),
            sp.GetRequiredService<InstanceSupervisor>(),
            sp.GetRequiredService<WorkspaceDefaults>()));

        return services;
    }
}

/// <summary>
/// Registration for the shared health ping use case (its clock seam is
/// the wall-clock adapter).
/// </summary>
public static class HealthRegistration
{
    public static IServiceCollection AddHealthPing(this IServiceCollection services)
    {
        services.AddSingleton<HealthClock, SystemClock>();
        services.AddSingleton<PingUseCase>();
        return services;
    }
}