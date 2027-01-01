using ControlPlane.Application.Workspaces;
using ControlPlane.Infrastructure.Locking;
using ControlPlane.Infrastructure.Shell;
using ControlPlane.Infrastructure.Workspaces;

namespace ControlPlane.Host.Endpoints;

/// <summary>
/// The UI shell: <c>GET /</c> and <c>/index.html</c> serve the
/// assembled control plane page (skeleton + partials); other
/// non-API GETs fall through to static files under the repo's
/// <c>src/ralphman/static/</c> tree. Unmatched POST/PUT/DELETE get the
/// JSON 404 the contract specifies.
/// </summary>
public static class ShellEndpoints
{
    public static void MapShellEndpoints(this WebApplication app, string staticRoot)
    {
        app.MapGet("/", () => ServeIndex(staticRoot));
        app.MapGet("/index.html", () => ServeIndex(staticRoot));

        app.MapMethods("/{**path}", ["POST", "PUT", "PATCH", "DELETE"],
            () => Results.Json(new { error = "Not found" }, statusCode: 404,
                contentType: "application/json; charset=utf-8"));

        // Catch-all static fallback (registered last so it never
        // shadows the API or shell routes).
        app.MapGet("/{**path}", (string path) => ServeStatic(staticRoot, path));
    }

    private static IResult ServeIndex(string staticRoot)
    {
        try
        {
            var html = ShellRenderer.RenderIndex(staticRoot);
            return Results.Content(html, "text/html; charset=utf-8");
        }
        catch (Exception exc) when (exc is IOException or InvalidOperationException or UnauthorizedAccessException)
        {
            // The render failed (missing/invalid partial): report, do
            // not hide it — mirrors the Python plane's 500.
            return Results.Text($"Index render failed: {exc.Message}",
                "text/plain; charset=utf-8", System.Text.Encoding.UTF8, statusCode: 500);
        }
    }

    private static IResult ServeStatic(string staticRoot, string path)
    {
        var full = ShellRenderer.ResolveStaticFile(staticRoot, path);
        if (full is null)
        {
            return Results.Json(new { error = "Not found" }, statusCode: 404,
                contentType: "application/json; charset=utf-8");
        }

        // Static assets must not be served from a stale browser cache
        // after fixes ship (same discipline as the Python plane).
        var bytes = File.ReadAllBytes(full);
        return Results.File(bytes, ShellRenderer.GuessContentType(full));
    }
}
