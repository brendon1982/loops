using ControlPlane.Application.Supervision;

namespace ControlPlane.Host.Endpoints;

/// <summary>
/// The shared wire helpers for the supervision routes: snake_case JSON
/// (the JS client consumes snake_case field names) and the <c>{"error": ...}</c> shape.
/// </summary>
internal static class SupervisionShared
{
    private const string JsonContentType = "application/json; charset=utf-8";

    public static IResult Json(object payload, int statusCode = 200) =>
        Results.Json(payload, statusCode: statusCode, contentType: JsonContentType);

    public static IResult Error(string message, int statusCode) =>
        Results.Json(new { error = message }, statusCode: statusCode, contentType: JsonContentType);
}
