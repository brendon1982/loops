using ControlPlane.Application.Supervision;
using ControlPlane.Host.Logging;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Logging;

namespace ControlPlane.Host.Registration;

/// <summary>
/// The application log port resolved from <c>ILogger</c>. One
/// registration under the port's interface name; every consumer
/// (supervision, peers, defaults, the executor) resolves the same
/// singleton through this binder.
/// </summary>
internal static class HostLog
{
    public static ILog Bind(IServiceProvider sp) =>
        sp.GetRequiredService<ControlPlane.Application.Supervision.ILog>();

    public static IServiceCollection AddHostLog(this IServiceCollection services)
    {
        services.AddSingleton<ControlPlane.Application.Supervision.ILog>(sp =>
            new MicrosoftLogAdapter(sp.GetRequiredService<ILoggerFactory>()
                .CreateLogger("ControlPlane.Supervision")));
        return services;
    }
}