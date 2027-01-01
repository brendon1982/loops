using ControlPlane.Kernel.TestHarnesses.Fixtures;

namespace ControlPlane.Kernel.TestHarnesses.Fixtures;

/// <summary>
/// The shell renderer's static root under a temp dir: control_plane.html
/// with every partial marker in place, the partials themselves, and an
/// app.js asset. Per-test construction; dispose removes the temp dir.
/// </summary>
public sealed class StaticRootFixture : IDisposable
{
    private StaticRootFixture(TempDataDirFixture dataDir) => DataDir = dataDir;

    public TempDataDirFixture DataDir { get; }

    /// <summary>The static root the renderer resolves against.</summary>
    public string StaticRoot { get; private set; } = string.Empty;

    public static StaticRootFixture Create()
    {
        var dataDir = TempDataDirFixture.Create();
        var fixture = new StaticRootFixture(dataDir);
        fixture.StaticRoot = Path.Combine(dataDir.DataDir, "static");

        Directory.CreateDirectory(Path.Combine(fixture.StaticRoot, "partials"));
        File.WriteAllText(Path.Combine(fixture.StaticRoot, "control_plane.html"), """
            <!DOCTYPE html>
            <html>
            <!-- partial: control_head.html -->
            <body><!-- partial: control_body.html --></body>
            </html>
            """);
        File.WriteAllText(Path.Combine(fixture.StaticRoot, "partials", "control_head.html"), "<head/>");
        File.WriteAllText(Path.Combine(fixture.StaticRoot, "partials", "control_body.html"), "body!");
        File.WriteAllText(Path.Combine(fixture.StaticRoot, "app.js"), "// client");
        return fixture;
    }

    public void Dispose() => DataDir.Dispose();
}
