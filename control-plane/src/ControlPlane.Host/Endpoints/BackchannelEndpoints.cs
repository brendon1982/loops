using System.Text.Json;
using ControlPlane.Application.Peers;
using ControlPlane.Host.Cors;
using Microsoft.AspNetCore.Builder;
using ControlPlane.Application.Workspaces;
using ControlPlane.Host.Execution;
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
        // The CORS opt-in (policy scoping: CorsPolicy.cs): any origin
        // may read this id-scoped route, on every status — the Python
        // plane's peers route sets the header before the lookup, so a
        // mapped 404 carries it there too (contract suite proves the
        // parity). The route maps a 404 IResult like any other, so no
        // success-only gate is needed here.
        app.MapGet("/api/workspaces/{id}/peers", async (string id,
            WorkspaceUseCases workspaces, PeersUseCases peers, UseCaseExecutor executor,
            CancellationToken cancellationToken) =>
            await executor.ExecuteAsync(async () =>
            {
                await workspaces.Get(id, cancellationToken);
                return Results.Json(new { peers = await peers.Snapshot(id) }, SnakeCaseJson,
                    statusCode: 200, contentType: WorkspaceEndpoints.JsonContentType);
            })).RequireCors(CorsPolicy.IdScopedRead);

        app.MapGet("/api/workspaces/{id}/events", StreamPeersEvents)
            .RequireCors(CorsPolicy.IdScopedRead);

        app.MapGet("/api/workspaces/{id}/drift", async (string id, WorkspaceUseCases workspaces,
            IDirectoryExists exists, UseCaseExecutor executor, CancellationToken cancellationToken) =>
            await executor.ExecuteAsync(async () =>
            {
                var entry = await workspaces.Get(id, cancellationToken);
                return Results.Json(DriftChecker.CheckEntry(entry, exists), SnakeCaseJson,
                    statusCode: 200, contentType: WorkspaceEndpoints.JsonContentType);
            }));
    }

    private static async Task<IResult> StreamPeersEvents(HttpContext context, string id,
        WorkspaceUseCases workspaces, PeersUseCases peers, PeersStreamHub hub,
        ILoggerFactory loggers, UseCaseExecutor executor, CancellationToken cancellationToken)
    {
        // The id pre-check runs through the executor as a result-less
        // use case: null is the check's own "id valid — keep
        // streaming" answer, a non-null is the mapped error result and
        // returns as the route's result, writing the same
        // {"error": ...} JSON body the route served directly before.
        IResult? failure = await executor.ExecuteCheckAsync(
            () => workspaces.Get(id, cancellationToken));
        if (failure is not null)
        {
            return failure;
        }

        // The stream itself is the framework's SSE result over the
        // hub's item stream (frames written by net10.0's SSE writer).
        // The cross-origin "*" comes from the CORS middleware instead
        // (this route's RequireCors opt-in; see CorsPolicy.cs) — on
        // this route the header is set regardless of the status,
        // matching the Python stream's shape.
        //
        // The framework writer sets its own Content-Type
        // ("text/event-stream", no charset) and Cache-Control
        // ("no-store, no-cache") during execution, overwriting
        // pre-set values; the contract-pinned ones are restored in
        // an OnStarting hook, which runs after the result has set
        // its headers and before Kestrel snapshots them (verified).
        // "Connection: close" is contract-pinned too, but Kestrel
        // drops it at send time (the connection lifecycle is the
        // server's); it is set for header-parity visibility, the wire
        // may not carry it.
        context.Response.OnStarting(() =>
        {
            context.Response.Headers["Content-Type"] = "text/event-stream; charset=utf-8";
            context.Response.Headers["Cache-Control"] = "no-cache";
            context.Response.Headers["Connection"] = "close";
            return Task.CompletedTask;
        });
        return new GoneClientGuardResult(TypedResults.ServerSentEvents(
            hub.StreamAsync(id, new { peers = await peers.Snapshot(id, context.RequestAborted) },
                context.RequestAborted)), loggers);
    }

    private static readonly JsonSerializerOptions SnakeCaseJson = WorkspaceEndpoints.SnakeCaseJson;
}

/// <summary>
/// Runs the inner result (the framework SSE result), ending the
/// stream calmly when the client is gone mid-write: the framework
/// writer's final flush surfaces the disconnect as an IOException /
/// HttpIOException there, which is a normal stream end, not a fault.
/// </summary>
file sealed class GoneClientGuardResult : IResult
{
    private readonly IResult _inner;
    private readonly ILoggerFactory _loggers;

    public GoneClientGuardResult(IResult inner, ILoggerFactory loggers)
    {
        _inner = inner;
        _loggers = loggers;
    }

    public async Task ExecuteAsync(HttpContext context)
    {
        try
        {
            await _inner.ExecuteAsync(context);
        }
        catch (Exception exc) when (exc is IOException || exc is HttpIOException)
        {
            // The client is gone mid-write; just end the stream.
            _loggers.CreateLogger("ControlPlane.Peers")
                .LogDebug(exc, "peers stream for '{Id}' ended with the client",
                    context.Request.RouteValues["id"]);
        }
    }
}