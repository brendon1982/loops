using System.Text.Json;
using System.Text.Json.Serialization;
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

        // The one CORS-scoped route: the identity header is set only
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

        app.MapPost("/api/workspaces", async (HttpContext context, WorkspaceUseCases workspaces) =>
        {
            try
            {
                var patch = await ReadPatchAsync(context);
                var created = workspaces.Create(patch);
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

        app.MapPut("/api/workspaces/{id}", async (string id, HttpContext context, WorkspaceUseCases workspaces) =>
        {
            try
            {
                var patch = await ReadPatchAsync(context);
                var updated = workspaces.Update(id, patch);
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

        app.MapDelete("/api/workspaces/{id}", (string id, WorkspaceUseCases workspaces) =>
        {
            try
            {
                workspaces.Delete(id);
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

    private const string JsonContentType = "application/json; charset=utf-8";

    /// <summary>
    /// Serialization options: snake_case property names, matching the
    /// Python payloads exactly (the default camelCase policy would
    /// rename every field).
    /// </summary>
    private static readonly JsonSerializerOptions SnakeCaseJson = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
    };

    /// <summary>The malformed-JSON error (raised by the body reader).</summary>
    private const string InvalidJsonMessage = "Request body must be valid JSON.";

    private static IResult Error(string message, int statusCode) =>
        Results.Json(new { error = message }, statusCode: statusCode, contentType: JsonContentType);

    /// <summary>
    /// Parses one request body into the update patch. Malformed JSON,
    /// a non-object body, and unknown fields all surface as errors the
    /// route maps to 400.
    /// </summary>
    private static async Task<WorkspacePatch> ReadPatchAsync(HttpContext context)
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
        // present, non-null name.
        var allowed = new HashSet<string>(WorkspaceBody.AllFields, StringComparer.Ordinal);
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
                + $"Allowed: {string.Join(", ", WorkspaceBody.AllFields)}.");
        }

        bool nameMissing = !root.TryGetProperty("name", out var nameElement)
            || nameElement.ValueKind == JsonValueKind.Null;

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

    private static string? ReadString(JsonElement root, string field)
    {
        if (!root.TryGetProperty(field, out var value))
        {
            return null;
        }

        return value.ValueKind switch
        {
            JsonValueKind.String => value.GetString(),
            // A non-string is a type error the store would reject:
            // reject here (null would mean "unchanged" and silently
            // accept the wrong type).
            _ => throw new RegistryValidationError($"{field} must be a string."),
        };
    }

    private static long? ReadLong(JsonElement root, string field)
    {
        if (!root.TryGetProperty(field, out var value))
        {
            return null;
        }

        if (value.ValueKind != JsonValueKind.Number || !value.TryGetInt64(out var number))
        {
            throw new RegistryValidationError("port must be an integer.");
        }

        return number;
    }

    /// <summary>Marker for the malformed-JSON 400 (carries no state).</summary>
    private sealed class MalformedJsonException : Exception
    {
        public MalformedJsonException(string message) : base(message)
        {
        }
    }
}
