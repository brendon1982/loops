using System.Text.Json;
using System.Text.Json.Serialization;
using ControlPlane.Application.Supervision;

namespace ControlPlane.Host.Endpoints;

/// <summary>
/// The shared wire helpers for the supervision routes: snake_case JSON
/// (the exact Python payload casing), the <c>{"error": ...}</c> shape,
/// and body draining so a POST never RSTs an unread request body.
/// </summary>
internal static class SupervisionShared
{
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

    public static IResult Json(object payload, int statusCode = 200) =>
        Results.Json(payload, SnakeCaseJson, statusCode: statusCode, contentType: JsonContentType);

    public static IResult Error(string message, int statusCode) =>
        Results.Json(new { error = message }, statusCode: statusCode, contentType: JsonContentType);

    public static async Task DrainAsync(HttpContext context)
    {
        using var body = new StreamReader(context.Request.Body);
        await body.ReadToEndAsync();
    }
}
