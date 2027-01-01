using System.Text.Json;
using ControlPlane.Application.Supervision;
using ControlPlane.Application.Workspaces;
using Microsoft.Extensions.Logging;

namespace ControlPlane.Host.Endpoints;

/// <summary>
/// The instance supervision routes (translation only):
/// <c>POST /api/workspaces/&lt;id&gt;/start</c>,
/// <c>POST /api/workspaces/&lt;id&gt;/stop</c>,
/// <c>GET /api/workspaces/&lt;id&gt;/status</c>, and the aggregate
/// <c>GET /api/workspaces-status</c>. Status-code mapping mirrors the
/// Python plane: start is 200 running / 500 when the process died
/// between spawn and probe / 409 already-running or spawn failure;
/// stop always answers the status payload; status 404s unknown ids;
/// the aggregate serves every entry in store list order.
/// </summary>
public static class SupervisionEndpoints
{
    public static void MapSupervisionEndpoints(this WebApplication app)
    {
        app.MapGet("/api/workspaces/{id}/status", (string id, WorkspaceUseCases workspaces,
            InstanceSupervisor supervisor) =>
        {
            WorkspaceEntry entry;
            try
            {
                entry = workspaces.Get(id);
            }
            catch (WorkspaceNotFoundError exc)
            {
                return SupervisionShared.Error(exc.Message, 404);
            }

            return SupervisionShared.Json(supervisor.Status(entry));
        });

        app.MapPost("/api/workspaces/{id}/start", async (string id, HttpContext context,
            WorkspaceUseCases workspaces, InstanceSupervisor supervisor, ILoggerFactory loggers) =>
        {
            // POST bodies are drained even when the route cannot use
            // them (the Python handler drains before answering, so a
            // client never gets an aborted read).
            await SupervisionShared.DrainAsync(context);
            WorkspaceEntry entry;
            try
            {
                entry = workspaces.Get(id);
            }
            catch (WorkspaceNotFoundError exc)
            {
                return SupervisionShared.Error(exc.Message, 404);
            }

            try
            {
                var status = supervisor.Launch(entry);
                // The manager raises on a failed launch, so a returned
                // result means the process was spawned; "stopped" here
                // means it died between spawn and the status probe —
                // reported as a 500 with the payload, not hidden.
                return SupervisionShared.Json(status,
                    status.Running ? 200 : 500);
            }
            catch (InstanceAlreadyRunningError exc)
            {
                // Already running: the instance state is unchanged.
                return SupervisionShared.Error(exc.Message, 409);
            }
            catch (Exception exc) when (exc is System.ComponentModel.Win32Exception
                || exc is InvalidOperationException
                || exc is System.IO.FileNotFoundException)
            {
                // A spawn failure (bad interpreter, missing script):
                // 409 with the message, matching the Python OSError path.
                loggers.CreateLogger("ControlPlane.Supervision").LogWarning(exc,
                    $"instance '{entry.Name}' spawn failed");
                return SupervisionShared.Error(
                    $"Failed to launch instance '{entry.Name}': {exc.Message}", 409);
            }
        });

        app.MapPost("/api/workspaces/{id}/stop", async (string id, HttpContext context,
            WorkspaceUseCases workspaces, InstanceSupervisor supervisor) =>
        {
            await SupervisionShared.DrainAsync(context);
            WorkspaceEntry entry;
            try
            {
                entry = workspaces.Get(id);
            }
            catch (WorkspaceNotFoundError exc)
            {
                return SupervisionShared.Error(exc.Message, 404);
            }

            return SupervisionShared.Json(supervisor.Stop(entry));
        });

        app.MapGet("/api/workspaces-status", (WorkspaceUseCases workspaces,
            InstanceSupervisor supervisor) =>
            SupervisionShared.Json(new { statuses = supervisor.Statuses(workspaces.List()) }));
    }
}
