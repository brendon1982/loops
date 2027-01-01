using System.Text.Json;
using ControlPlane.Application.Peers;
using ControlPlane.Application.Supervision;
using ControlPlane.Application.Workspaces;
using Microsoft.Extensions.Logging;

namespace ControlPlane.Host.Endpoints;

/// <summary>
/// The workspace-page back-channel (translation only):
/// <c>GET /api/workspaces/&lt;id&gt;/peers</c>, the SSE stream
/// <c>GET /api/workspaces/&lt;id&gt;/events</c>, and the per-entry
/// drift report <c>GET /api/workspaces/&lt;id&gt;/drift</c> (the
/// registry-wide aggregate lives with the CRUD routes, which must see
/// the literal <c>drift</c> segment before an id lookup). Both
/// back-channel routes answer any origin — registry ids are uuid4 and
/// are treated as non-secret capabilities under the desktop loopback
/// threat model (the contract doc's CORS scoping).
/// </summary>
public static class BackchannelEndpoints
{
    /// <summary>
    /// The heartbeat interval (seconds): a <c>: ping</c> comment frame
    /// after this much silence keeps the connection and intermediaries
    /// honest (the Python <c>PEERS_HEARTBEAT_SECONDS</c>).
    /// </summary>
    public const double HeartbeatSeconds = 15.0;

    public static void MapBackchannelEndpoints(this WebApplication app)
    {
        app.MapGet("/api/workspaces/{id}/peers", (HttpContext context, string id,
            WorkspaceUseCases workspaces, PeersUseCases peers) =>
        {
            try
            {
                workspaces.Get(id);
            }
            catch (WorkspaceNotFoundError exc)
            {
                return Error(exc.Message, 404);
            }

            // The cross-origin "*" header: this route is id-scoped
            // read-only, so any origin may read it (contract doc).
            context.Response.Headers["Access-Control-Allow-Origin"] = "*";
            return Results.Json(new { peers = peers.Snapshot(id) }, SnakeCaseJson,
                statusCode: 200, contentType: WorkspaceEndpoints.JsonContentType);
        });

        app.MapGet("/api/workspaces/{id}/events", StreamPeersEvents);

        app.MapGet("/api/workspaces/{id}/drift", (string id, WorkspaceUseCases workspaces,
            IDirectoryExists exists) =>
        {
            WorkspaceEntry entry;
            try
            {
                entry = workspaces.Get(id);
            }
            catch (WorkspaceNotFoundError exc)
            {
                return Error(exc.Message, 404);
            }

            return Results.Json(DriftChecker.CheckEntry(entry, exists), SnakeCaseJson,
                statusCode: 200, contentType: WorkspaceEndpoints.JsonContentType);
        });
    }

    private static async Task StreamPeersEvents(HttpContext context, string id,
        WorkspaceUseCases workspaces, PeersUseCases peers, IPeersEventStream bus,
        IHeartbeatClock heartbeat, ILoggerFactory loggers)
    {
        try
        {
            workspaces.Get(id);
        }
        catch (WorkspaceNotFoundError exc)
        {
            context.Response.StatusCode = 404;
            await context.Response.WriteAsJsonAsync(new { error = exc.Message },
                WorkspaceEndpoints.SnakeCaseJson);
            return;
        }

        // The stream headers, exactly as the Python handler writes
        // them — including the cross-origin "*" this route owns itself.
        context.Response.StatusCode = 200;
        context.Response.Headers["Content-Type"] = "text/event-stream; charset=utf-8";
        context.Response.Headers["Cache-Control"] = "no-cache";
        context.Response.Headers["Connection"] = "close";
        context.Response.Headers["Access-Control-Allow-Origin"] = "*";

        // Subscribe BEFORE the first snapshot is written: an update
        // cannot slip between snapshot and subscription; a subscriber
        // that briefly sees a duplicate snapshot is harmless because
        // frames are replace-wholesale.
        await using var subscription = bus.Subscribe(id, context.RequestAborted);
        await WriteFrameAsync(context.Response.Body, "peers_snapshot",
            new { peers = peers.Snapshot(id) });
        await context.Response.Body.FlushAsync();

        var log = loggers.CreateLogger("ControlPlane.Peers");
        try
        {
            while (!context.RequestAborted.IsCancellationRequested)
            {
                PeerEvent? peerEvent;
                try
                {
                    // The read waits up to one heartbeat of silence:
                    // an event arrives, or the ping keeps the connection
                    // (and intermediaries) honest.
                    using var waitCts = CancellationTokenSource.CreateLinkedTokenSource(
                        context.RequestAborted);
                    waitCts.CancelAfter(heartbeat.HeartbeatInterval);
                    peerEvent = await subscription.ReadAsync(waitCts.Token);
                }
                catch (OperationCanceledException) when (!context.RequestAborted.IsCancellationRequested)
                {
                    // Heartbeat deadline: silence, not disconnect.
                    await WriteRawAsync(context.Response.Body, ": ping\n\n");
                    await context.Response.Body.FlushAsync();
                    continue;
                }

                if (peerEvent is null)
                {
                    // Shutdown was requested (or the channel closed):
                    // exit instead of waiting out the heartbeat.
                    break;
                }

                await WriteFrameAsync(context.Response.Body, peerEvent.Type, peerEvent.Payload);
                await context.Response.Body.FlushAsync();
            }
        }
        catch (Exception exc) when (exc is IOException || exc is HttpIOException)
        {
            // The client is gone; just unsubscribe and exit.
            log.LogDebug(exc, $"peers stream for '{id}' ended with the client");
        }
        finally
        {
            await subscription.DisposeAsync();
        }
    }

    private static readonly JsonSerializerOptions FrameJson = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
    };

    private static readonly JsonSerializerOptions SnakeCaseJson = WorkspaceEndpoints.SnakeCaseJson;

    private static IResult Error(string message, int statusCode) =>
        WorkspaceEndpoints.Error(message, statusCode);

    /// <summary>
    /// Writes one <c>event:</c>/<c>data:</c> SSE frame, exactly the
    /// Python shape: <c>event: &lt;type&gt;\ndata: &lt;json&gt;\n\n</c>,
    /// one write per frame, flushed by the caller.
    /// </summary>
    internal static async Task WriteFrameAsync(Stream stream, string eventType, object payload)
    {
        var data = JsonSerializer.Serialize(payload, FrameJson);
        await WriteRawAsync(stream, $"event: {eventType}\ndata: {data}\n\n");
    }

    internal static async Task WriteRawAsync(Stream stream, string text)
    {
        await stream.WriteAsync(System.Text.Encoding.UTF8.GetBytes(text));
    }
}