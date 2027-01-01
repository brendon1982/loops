using System.Text.Json;
using ControlPlane.Application.Peers;
using ControlPlane.Application.Supervision;
using ControlPlane.Application.Workspaces;
using ControlPlane.Host.Execution;
using Microsoft.Extensions.Logging;

namespace ControlPlane.Host.Endpoints;

/// <summary>
/// The instance supervision routes (translation only):
/// <c>POST /api/workspaces/&lt;id&gt;/start</c>,
/// <c>POST /api/workspaces/&lt;id&gt;/stop</c>,
/// <c>GET /api/workspaces/&lt;id&gt;/status</c>, and the aggregate
/// <c>GET /api/workspaces-status</c>. Every use-case invocation runs
/// through the <see cref="UseCaseExecutor"/> seam, which owns the
/// exception → status mapping in one table. Status-code mapping mirrors
/// the Python plane: start is 200 running / 500 when the process died
/// between spawn and probe / 409 already-running or spawn failure;
/// stop always answers the status payload; status 404s unknown ids;
/// the aggregate serves every entry in store list order.
/// </summary>
public static class SupervisionEndpoints
{
    public static void MapSupervisionEndpoints(this WebApplication app)
    {
        app.MapGet("/api/workspaces/{id}/status", async (string id, WorkspaceUseCases workspaces,
            InstanceSupervisor supervisor, UseCaseExecutor executor, CancellationToken cancellationToken) =>
            await executor.ExecuteAsync(async () =>
            {
                var entry = await workspaces.Get(id, cancellationToken);
                return SupervisionShared.Json(supervisor.Status(entry));
            }));

        app.MapPost("/api/workspaces/{id}/start", async (string id, HttpContext context,
            WorkspaceUseCases workspaces, InstanceSupervisor supervisor, PeersUseCases peers,
            ILoggerFactory loggers, UseCaseExecutor executor, CancellationToken cancellationToken) =>
        {
            // POST bodies are drained even when the route cannot use
            // them (the Python handler drains before answering, so a
            // client never gets an aborted read).
            await SupervisionShared.DrainAsync(context);

            // The spawn-failure 409 is route-shaped: it carries the
            // entry name in the message and a warning log, so the
            // route catches it locally; every other failure (unknown
            // id 404, already-running 409) goes through the executor's
            // global table.
            try
            {
                return await executor.ExecuteAsync(async () =>
                {
                    var entry = await workspaces.Get(id, cancellationToken);
                    var status = supervisor.Launch(entry);
                    // The manager raises on a failed launch, so a returned
                    // result means the process was spawned; "stopped" here
                    // means it died between spawn and the status probe —
                    // reported as a 500 with the payload, not hidden.
                    var result = SupervisionShared.Json(status, status.Running ? 200 : 500);
                    if (status.Running)
                    {
                        // A running spawn is a registry-visible mutation:
                        // broadcast a fresh peers snapshot (best-effort).
                        await BroadcastPeersUpdated(peers, loggers);
                    }

                    return result;
                });
            }
            catch (Exception exc) when (exc is System.ComponentModel.Win32Exception
                || exc is InvalidOperationException
                || exc is System.IO.FileNotFoundException)
            {
                // A spawn failure (bad interpreter, missing script):
                // 409 with the message, matching the Python OSError path.
                loggers.CreateLogger("ControlPlane.Supervision").LogWarning(exc,
                    $"instance '{id}' spawn failed");
                return SupervisionShared.Error(
                    $"Failed to launch instance '{id}': {exc.Message}", 409);
            }
        });

        app.MapPost("/api/workspaces/{id}/stop", async (string id, HttpContext context,
            WorkspaceUseCases workspaces, InstanceSupervisor supervisor, PeersUseCases peers,
            ILoggerFactory loggers, UseCaseExecutor executor, CancellationToken cancellationToken) =>
        {
            await SupervisionShared.DrainAsync(context);
            return await executor.ExecuteAsync(async () =>
            {
                var entry = await workspaces.Get(id, cancellationToken);
                var stopped = await supervisor.StopAsync(entry);
                // A stop is a registry-visible mutation even when the
                // instance was not running (the no-op still answers):
                // broadcast a fresh peers snapshot (best-effort).
                await BroadcastPeersUpdated(peers, loggers);
                return SupervisionShared.Json(stopped);
            });
        });

        app.MapGet("/api/workspaces-status", async (WorkspaceUseCases workspaces,
            InstanceSupervisor supervisor, UseCaseExecutor executor, CancellationToken cancellationToken) =>
            await executor.ExecuteAsync(async () =>
                SupervisionShared.Json(new { statuses = supervisor.Statuses(
                    await workspaces.List(cancellationToken)) })));
    }

    /// <summary>
    /// Broadcasts a fresh peers snapshot after a successful mutation.
    /// Best-effort: a failed publish never breaks the mutation that
    /// already succeeded — it is logged at debug and swallowed (the
    /// Python route's <c>_publish_peers_updated</c> discipline).
    /// </summary>
    internal static async Task BroadcastPeersUpdated(PeersUseCases peers,
        ILoggerFactory loggers)
    {
        try
        {
            await peers.BroadcastPeersUpdated();
        }
        catch (Exception exc)
        {
            loggers.CreateLogger("ControlPlane.Peers").LogDebug(exc,
                "peers snapshot publish failed");
        }
    }
}
