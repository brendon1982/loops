using System.Text.Json;
using System.Text.Json.Serialization;

namespace ControlPlane.Host.Json;

/// <summary>
/// The host's ONE JSON wire configuration: snake_case property names
/// everywhere, no per-payload options. Snake_case is the contract —
/// it matches the Python payloads exactly (the framework default would
/// rename every field to camelCase).
///
/// Two seams read the same policy:
/// - <see cref="Configure"/> applies it to the framework's per-request
///   JSON options — the Minimal-API result writers (<c>Results.Json</c>,
///   <c>TypedResults.Json</c>, and the SSE writer's frame data) all
///   serialize through those options, so route call sites stay
///   options-free.
/// - <see cref="Options"/> is the same configuration as a static, for
///   direct <c>JsonSerializer</c> call sites that bypass the framework
///   (e.g. the peers SSE hub's frame serialization).
/// </summary>
public static class ControlPlaneJson
{
    /// <summary>
    /// The shared options: snake_case property names. Read-only after
    /// startup; the framework seam copies its policy from here.
    /// </summary>
    public static JsonSerializerOptions Options { get; } = new(JsonSerializerDefaults.Web)
    {
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
    };

    /// <summary>
    /// Applies <see cref="Options"/>'s naming policy to the framework's
    /// per-request JSON options. Call once, at composition, before
    /// Build().
    /// </summary>
    public static void Configure(WebApplicationBuilder builder) =>
        builder.Services.ConfigureHttpJsonOptions(o =>
            o.SerializerOptions.PropertyNamingPolicy = Options.PropertyNamingPolicy);
}