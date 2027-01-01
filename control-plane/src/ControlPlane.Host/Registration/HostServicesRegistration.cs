using ControlPlane.Host.Cors;
using ControlPlane.Host.Endpoints;
using ControlPlane.Host.Execution;
using ControlPlane.Host.Registration;
using Microsoft.Extensions.DependencyInjection;

namespace Microsoft.Extensions.DependencyInjection;

/// <summary>
/// Host plumbing registrations: the log port over <c>ILogger</c>, the
/// heartbeat timing seam for the peers SSE stream, the single CORS
/// policy, and the executor seam through which endpoints invoke use
/// cases.
/// </summary>
public static class HostServicesRegistration
{
    public static IServiceCollection AddHostServices(this IServiceCollection services)
    {
        services.AddHostLog();
        services.AddSingleton<IHeartbeatClock, SystemHeartbeatClock>();
        services.AddSingleton<IPeersEventClock, SystemPeersEventClock>();
        services.AddSingleton<PeersStreamHub>();

        // The single seam through which endpoints invoke use cases: it
        // owns the exception → status mapping in one global table.
        services.AddSingleton(sp => new UseCaseExecutor(HostLog.Bind(sp)));

        // The single CORS policy (scoping rationale: CorsPolicy.cs): any
        // origin, opted into per route with RequireCors. The identity
        // route's "200 only" scoping rides on a response-start gate the
        // route registers (CorsPolicy.ApplySuccessOnlyHeaders) — the
        // middleware applies headers eagerly, on error statuses alike.
        services.AddCors(options => options.AddPolicy(CorsPolicy.IdScopedRead, policy =>
            policy.AllowAnyOrigin()));

        return services;
    }
}