using System.Text.Json;
using System.Text.Json.Serialization;
using ControlPlane.Application.Peers;
using ControlPlane.Host.Cors;
using ControlPlane.Application.Workspaces;
using ControlPlane.Host.Execution;

namespace ControlPlane.Host.Endpoints;

/// <summary>
/// The registry CRUD routes (translation only): wire JSON in/out and
/// the application types through the use cases. Every use-case
/// invocation (and body read) runs through the <see cref="UseCaseExecutor"/>
/// seam, which owns the exception → status mapping in one table — no
/// per-route try/catch. JSON casing matches the Python payloads exactly
/// (snake_case) — the existing JS client consumes them. The CORS
/// identity header is emitted ONLY on a successful GET of one entry by
/// id — the IdScopedRead policy opt-in on the identity route (policy
/// scoping: CorsPolicy.cs), exactly as the Python plane scopes it.
/// </summary>
public static class WorkspaceEndpoints
{
    public static void MapWorkspaceEndpoints(this WebApplication app)
    {
        app.MapGet("/api/workspaces", async (WorkspaceUseCases workspaces, UseCaseExecutor executor,
            CancellationToken cancellationToken) =>
            await executor.ExecuteAsync(async () =>
                Results.Json(new { workspaces = await workspaces.List(cancellationToken) }, SnakeCaseJson,
                    statusCode: 200, contentType: JsonContentType)));

        // The registry-wide drift aggregate: entry ids are 32-hex, so
        // the literal "drift" segment can never be a real id — this
        // route is registered before the id-scoped ones (verified
        // against minimal-API route precedence) and stays reachable.
        app.MapGet("/api/workspaces/drift", async (WorkspaceUseCases workspaces,
            IDirectoryExists exists, UseCaseExecutor executor, CancellationToken cancellationToken) =>
            await executor.ExecuteAsync(async () =>
                Results.Json(DriftChecker.CheckRegistry(await workspaces.List(cancellationToken), exists),
                    SnakeCaseJson, statusCode: 200, contentType: JsonContentType)));

        // The one CORS-scoped identity route: the header lands only on
        // a 200 — every error (including the malformed-id 404) stays
        // header-free. The success-only gate runs as a response-start
        // callback (policy scoping: CorsPolicy.cs): the CORS
        // middleware's own pass happens before the executor maps any
        // failure, so the middleware alone cannot tell success from
        // error here.
        app.MapGet("/api/workspaces/{id}", async (HttpContext context,
            string id, WorkspaceUseCases workspaces, UseCaseExecutor executor,
            CancellationToken cancellationToken) =>
                await executor.ExecuteAsync(async () =>
                {
                    var entry = await workspaces.Get(id, cancellationToken);
                    context.Response.OnStarting(() =>
                        Task.Run(() => CorsPolicy.ApplySuccessOnlyHeaders(context)));
                    return Results.Json(entry, SnakeCaseJson, statusCode: 200, contentType: JsonContentType);
                })).RequireCors(CorsPolicy.IdScopedRead);

        app.MapPost("/api/workspaces", async (HttpContext context, WorkspaceUseCases workspaces,
            PeersUseCases peers, Microsoft.Extensions.Logging.ILoggerFactory loggers,
            UseCaseExecutor executor, CancellationToken cancellationToken) =>
            await executor.ExecuteAsync(async () =>
            {
                var patch = await ReadPatchAsync(context);
                var created = await workspaces.Create(patch, cancellationToken);
                await SupervisionEndpoints.BroadcastPeersUpdated(peers, loggers);
                return Results.Json(created, SnakeCaseJson, statusCode: 201, contentType: JsonContentType);
            }));

        app.MapPut("/api/workspaces/{id}", async (string id, HttpContext context,
            WorkspaceUseCases workspaces, PeersUseCases peers,
            Microsoft.Extensions.Logging.ILoggerFactory loggers,
            UseCaseExecutor executor, CancellationToken cancellationToken) =>
            await executor.ExecuteAsync(async () =>
            {
                var patch = await ReadPatchAsync(context);
                var updated = await workspaces.Update(id, patch, cancellationToken);
                await SupervisionEndpoints.BroadcastPeersUpdated(peers, loggers);
                return Results.Json(updated, SnakeCaseJson, statusCode: 200, contentType: JsonContentType);
            }));

        app.MapDelete("/api/workspaces/{id}", async (string id, WorkspaceUseCases workspaces,
            PeersUseCases peers, Microsoft.Extensions.Logging.ILoggerFactory loggers,
            UseCaseExecutor executor, CancellationToken cancellationToken) =>
            await executor.ExecuteAsync(async () =>
            {
                await workspaces.Delete(id, cancellationToken);
                await SupervisionEndpoints.BroadcastPeersUpdated(peers, loggers);
                return Results.Json(new { ok = true }, statusCode: 200, contentType: JsonContentType);
            }));
    }

    internal const string JsonContentType = "application/json; charset=utf-8";

    /// <summary>
    /// Serialization options: snake_case property names, matching the
    /// Python payloads exactly (the default camelCase policy would
    /// rename every field).
    /// </summary>
    internal static readonly JsonSerializerOptions SnakeCaseJson = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
    };

    /// <summary>The malformed-JSON error (raised by the body reader).</summary>
    internal const string InvalidJsonMessage = "Request body must be valid JSON.";

    /// <summary>
    /// Parses one request body into the update patch. Malformed JSON,
    /// a non-object body, and unknown fields all surface as named
    /// exceptions the executor maps to 400. Every recognized field keeps its three-state
    /// wire marker (absent / explicit null / value) — the distinction
    /// create-time default resolution and update merging key on.
    /// </summary>
    internal static async Task<WorkspacePatch> ReadPatchAsync(HttpContext context)
    {
        JsonDocument document;
        try
        {
            using var body = new StreamReader(context.Request.Body);
            var text = await body.ReadToEndAsync();
            document = JsonDocument.Parse(string.IsNullOrWhiteSpace(text) ? "{}" : text);
        }
        catch (JsonException)
        {
            throw new MalformedJsonException(InvalidJsonMessage);
        }

        var root = document.RootElement;
        if (root.ValueKind != JsonValueKind.Object)
        {
            document.Dispose();
            throw new RegistryValidationError("Request body must be a JSON object.");
        }

        // Unknown fields are rejected on both verbs (the route layer
        // owns this in Python too); create additionally requires a
        // present, non-null name (the use case's RequireValue).
        var allowed = new HashSet<string>(AllFields, StringComparer.Ordinal);
        var unknown = root.EnumerateObject()
            .Select(p => p.Name)
            .Where(n => !allowed.Contains(n))
            .OrderBy(n => n, StringComparer.Ordinal)
            .ToList();
        if (unknown.Count > 0)
        {
            document.Dispose();
            throw new RegistryValidationError(
                $"Unknown field(s): {string.Join(", ", unknown)}. "
                + $"Allowed: {string.Join(", ", AllFields)}.");
        }

        var patch = new WorkspacePatch(
            ReadString(root, "name"),
            ReadString(root, "workspace_directory"),
            ReadString(root, "data_dir"),
            ReadString(root, "worktree_root"),
            ReadString(root, "dist_dir"),
            ReadString(root, "launch_command"),
            ReadLong(root, "port"));
        document.Dispose();
        return patch;
    }

    /// <summary>The fields a create/update body may carry (create requires name).</summary>
    internal static readonly string[] AllFields =
    [
        "name", "workspace_directory", "data_dir", "worktree_root",
        "dist_dir", "launch_command", "port",
    ];

    private static StringField ReadString(JsonElement root, string field)
    {
        if (!root.TryGetProperty(field, out var value))
        {
            return StringField.Omitted;
        }

        return value.ValueKind switch
        {
            JsonValueKind.Null => StringField.Null,
            JsonValueKind.String => StringField.Of(value.GetString()),
            // A non-string is a type error the field rules reject:
            // carried as an absent marker so RequireValue raises the
            // same message an explicit null would.
            _ => StringField.Omitted,
        };
    }

    private static LongField ReadLong(JsonElement root, string field)
    {
        if (!root.TryGetProperty(field, out var value))
        {
            return LongField.Omitted;
        }

        if (value.ValueKind == JsonValueKind.Null)
        {
            return LongField.Null;
        }

        if (value.ValueKind != JsonValueKind.Number || !value.TryGetInt64(out var number))
        {
            throw new RegistryValidationError("port must be an integer.");
        }

        return LongField.Of(number);
    }

    /// <summary>
    /// Malformed-JSON body error: mapped to 400 by the executor's
    /// global table (the body reader raises it inside the executed
    /// lambda).
    /// </summary>
    internal sealed class MalformedJsonException : Exception
    {
        public MalformedJsonException(string message) : base(message)
        {
        }
    }
}