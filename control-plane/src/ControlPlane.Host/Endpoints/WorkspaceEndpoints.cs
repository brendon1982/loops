using System.Text.Json;
using System.Text.Json.Serialization;
using ControlPlane.Application.Peers;
using ControlPlane.Application.Supervision;
using ControlPlane.Application.Workspaces;

namespace ControlPlane.Host.Endpoints;

/// <summary>
/// The registry CRUD routes (translation only): wire JSON in/out,
/// application types through the use cases, exceptions to status codes
/// (404 unknown/malformed id, 409 duplicate, 400 validation/JSON).
/// JSON casing matches the Python payloads exactly (snake_case) — the
/// existing JS client consumes them. The CORS identity header is
/// emitted ONLY on a successful GET of one entry by id, exactly as the
/// Python plane scopes it.
/// </summary>
public static class WorkspaceEndpoints
{
    public static void MapWorkspaceEndpoints(this WebApplication app)
    {
        app.MapGet("/api/workspaces", (WorkspaceUseCases workspaces) =>
            Results.Json(new { workspaces = workspaces.List() }, SnakeCaseJson,
                statusCode: 200, contentType: JsonContentType));

        // The registry-wide drift aggregate: entry ids are 32-hex, so
        // the literal "drift" segment can never be a real id — this
        // route is registered before the id-scoped ones (verified
        // against minimal-API route precedence) and stays reachable.
        app.MapGet("/api/workspaces/drift", (WorkspaceUseCases workspaces,
            IDirectoryExists exists) =>
            Results.Json(DriftChecker.CheckRegistry(workspaces.List(), exists),
                SnakeCaseJson, statusCode: 200, contentType: JsonContentType));

        // The one CORS-scoped identity route: the header is set only
        // after a successful lookup — every error (including the
        // malformed-id 404) stays header-free.
        app.MapGet("/api/workspaces/{id}",
            async (HttpContext context, string id, WorkspaceUseCases workspaces) =>
            {
                try
                {
                    var entry = workspaces.Get(id);
                    context.Response.Headers["Access-Control-Allow-Origin"] = "*";
                    return Results.Json(entry, SnakeCaseJson, statusCode: 200, contentType: JsonContentType);
                }
                catch (WorkspaceNotFoundError exc)
                {
                    return Error(exc.Message, 404);
                }
            });

        app.MapPost("/api/workspaces", async (HttpContext context, WorkspaceUseCases workspaces,
            PeersUseCases peers, Microsoft.Extensions.Logging.ILoggerFactory loggers) =>
        {
            try
            {
                var patch = await ReadPatchAsync(context);
                var created = workspaces.Create(patch);
                SupervisionEndpoints.BroadcastPeersUpdated(peers, loggers);
                return Results.Json(created, SnakeCaseJson, statusCode: 201, contentType: JsonContentType);
            }
            catch (MalformedJsonException)
            {
                return Error(InvalidJsonMessage, 400);
            }
            catch (DuplicateEntryError exc)
            {
                return Error(exc.Message, 409);
            }
            catch (RegistryValidationError exc)
            {
                return Error(exc.Message, 400);
            }
        });

        app.MapPut("/api/workspaces/{id}", async (string id, HttpContext context,
            WorkspaceUseCases workspaces, PeersUseCases peers,
            Microsoft.Extensions.Logging.ILoggerFactory loggers) =>
        {
            try
            {
                var patch = await ReadPatchAsync(context);
                var updated = workspaces.Update(id, patch);
                SupervisionEndpoints.BroadcastPeersUpdated(peers, loggers);
                return Results.Json(updated, SnakeCaseJson, statusCode: 200, contentType: JsonContentType);
            }
            catch (MalformedJsonException)
            {
                return Error(InvalidJsonMessage, 400);
            }
            catch (WorkspaceNotFoundError exc)
            {
                return Error(exc.Message, 404);
            }
            catch (DuplicateEntryError exc)
            {
                return Error(exc.Message, 409);
            }
            catch (RegistryValidationError exc)
            {
                return Error(exc.Message, 400);
            }
        });

        app.MapDelete("/api/workspaces/{id}", (string id, WorkspaceUseCases workspaces,
            PeersUseCases peers, Microsoft.Extensions.Logging.ILoggerFactory loggers) =>
        {
            try
            {
                workspaces.Delete(id);
                SupervisionEndpoints.BroadcastPeersUpdated(peers, loggers);
                return Results.Json(new { ok = true }, statusCode: 200, contentType: JsonContentType);
            }
            catch (WorkspaceNotFoundError exc)
            {
                return Error(exc.Message, 404);
            }
            catch (InstanceRunningDeleteRefusalError exc)
            {
                // The entry's instance is running under this control
                // plane: refuse so a served workspace is never
                // forgotten out from under it.
                return Error(exc.Message, 409);
            }
        });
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

    internal static IResult Error(string message, int statusCode) =>
        Results.Json(new { error = message }, statusCode: statusCode, contentType: JsonContentType);

    /// <summary>
    /// Parses one request body into the update patch. Malformed JSON,
    /// a non-object body, and unknown fields all surface as errors the
    /// route maps to 400. Every recognized field keeps its three-state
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

    /// <summary>Marker for the malformed-JSON 400 (carries no state).</summary>
    private sealed class MalformedJsonException : Exception
    {
        public MalformedJsonException(string message) : base(message)
        {
        }
    }
}