using ControlPlane.Application.Peers;
using ControlPlane.Application.Supervision;
using ControlPlane.Application.Workspaces;

namespace ControlPlane.Host.Lifetime;

/// <summary>
/// Host shutdown wiring: produces the instance teardown on the
/// ApplicationStopping hook and joins it on ApplicationStopped. The
/// teardown itself (open streams signalled, every managed instance
/// stopped) lives here so the composition root only wires the hooks.
/// </summary>
public static class HostLifetimeTeardown
{
    /// <summary>
    /// Registers the lifetime hooks for instance teardown. The
    /// teardown runs on the ApplicationStopping hook (the host's
    /// shutdown token flows into the grace waits) and is JOINED on
    /// ApplicationStopped — the hook itself stays fast, so the stop
    /// request goes out immediately and every launched instance has
    /// stopped before the data-dir lock is released. Each stop is
    /// bounded by its grace period, so the join cannot hang; a
    /// cancelled wait surfaces as the stop's cancellation, which the
    /// teardown swallows per-instance (teardown never raises).
    /// </summary>
    /// <param name="app">The running web application.</param>
    /// <param name="stoppingCts">
    /// Token source the caller owns; its token flows into the
    /// teardown's grace waits. Disposed by the caller after the app
    /// has run.
    /// </param>
    public static void UseInstanceTeardown(this WebApplication app, CancellationTokenSource stoppingCts)
    {
        // The stopping hook produces the teardown task and hands it to
        // the completion source — captured once, at the point of
        // production. ASP.NET guarantees ApplicationStopping completes
        // before ApplicationStopped fires, so the source is always set
        // by the time the stopped hook awaits it.
        var teardownArrived = new TaskCompletionSource<Task>(
            TaskCreationOptions.RunContinuationsAsynchronously);
        app.Lifetime.ApplicationStopping.Register(() =>
            teardownArrived.SetResult(TeardownInstancesAsync(app, stoppingCts.Token)));
        app.Lifetime.ApplicationStopped.Register(() =>
            JoinTeardownAsync(teardownArrived.Task).GetAwaiter().GetResult());
    }

    static async Task TeardownInstancesAsync(WebApplication app, CancellationToken cancellationToken)
    {
        // Open peers SSE streams exit promptly: the bus asks every held
        // stream to stop instead of letting it wait out the heartbeat.
        try
        {
            app.Services.GetRequiredService<IPeersEventStream>().RequestShutdown();
        }
        catch (Exception exc)
        {
            Console.Error.WriteLine(
                $"[control-plane] peers shutdown signal failed: {exc.Message}");
        }

        try
        {
            using var scope = app.Services.CreateScope();
            var supervisor = scope.ServiceProvider.GetRequiredService<InstanceSupervisor>();
            var workspaces = scope.ServiceProvider.GetRequiredService<WorkspaceUseCases>();
            await supervisor.ShutdownAsync(await workspaces.List(), cancellationToken);
        }
        catch (Exception exc)
        {
            // Teardown must never raise: a failed stop is logged, never
            // fatal, and the lock release by the caller always happens.
            Console.Error.WriteLine(
                $"[control-plane] instance shutdown during stop failed: {exc.Message}");
        }
    }

    // Joins the teardown task the stopping hook captured. A failed
    // teardown is logged, never fatal, and the caller's lock release
    // always happens.
    static async Task JoinTeardownAsync(Task teardown)
    {
        try
        {
            await teardown;
        }
        catch (Exception exc)
        {
            Console.Error.WriteLine(
                $"[control-plane] instance shutdown join failed: {exc.Message}");
        }
    }
}