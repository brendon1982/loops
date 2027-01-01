namespace ControlPlane.Infrastructure.Shell;

/// <summary>
/// Assembles the control plane's HTML shell from its skeleton
/// (<c>control_plane.html</c>) and partials: each
/// <c>&lt;!-- partial: NAME --&gt;</c> marker is replaced with the
/// contents of <c>partials/NAME</c> (the outcome the Python plane's
/// index_render produces, per docs/control-plane-api.md). Names
/// containing traversal or separators are rejected; a missing or
/// invalid partial fails the render.
/// </summary>
public static class ShellRenderer
{
    private static readonly System.Text.RegularExpressions.Regex PartialMarker =
        new(@"<!--\s*partial:\s*([^\s>]+?)\s*-->",
            System.Text.RegularExpressions.RegexOptions.Compiled);

    public static string RenderIndex(string staticRoot)
    {
        var template = File.ReadAllText(Path.Combine(staticRoot, "control_plane.html"));
        var partialsDir = Path.Combine(staticRoot, "partials");
        return PartialMarker.Replace(template, match =>
        {
            var name = match.Groups[1].Value;
            if (name.Contains("..") || name.Contains('/') || name.Contains('\\'))
            {
                throw new InvalidOperationException($"Invalid partial name: {name}");
            }

            var full = Path.Combine(partialsDir, name);
            if (!File.Exists(full))
            {
                throw new InvalidOperationException($"Missing partial: {name}");
            }

            return File.ReadAllText(full);
        });
    }

    /// <summary>
    /// Maps one static request path to its file under the static root,
    /// or <c>null</c> when the path is unsafe (traversal/absolute) or
    /// the file does not exist.
    /// </summary>
    public static string? ResolveStaticFile(string staticRoot, string relativePath)
    {
        if (string.IsNullOrEmpty(relativePath))
        {
            return null;
        }

        var normalized = Path.GetFullPath(Path.Combine(staticRoot, relativePath.Replace('/', Path.DirectorySeparatorChar)));
        var rootFull = Path.GetFullPath(staticRoot);
        if (!normalized.StartsWith(rootFull + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
        {
            return null;
        }

        return File.Exists(normalized) ? normalized : null;
    }

    /// <summary>Content type by extension (the set the Python plane serves).</summary>
    public static string GuessContentType(string path)
    {
        return Path.GetExtension(path).ToLowerInvariant() switch
        {
            ".html" => "text/html; charset=utf-8",
            ".css" => "text/css; charset=utf-8",
            ".js" => "application/javascript; charset=utf-8",
            ".json" => "application/json; charset=utf-8",
            ".svg" => "image/svg+xml",
            ".png" => "image/png",
            ".ico" => "image/x-icon",
            _ => "application/octet-stream",
        };
    }
}
