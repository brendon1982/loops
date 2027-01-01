using ControlPlane.Infrastructure.Shell;

namespace ControlPlane.UnitTests;

/// <summary>
/// The shell assembly and static-file resolution: partial markers are
/// substituted from <c>partials/</c>, traversal names are rejected,
/// and static paths outside the static root never resolve.
/// </summary>
[TestFixture]
public class ShellRendererTests : RegistryTempDirFixture
{
    private string StaticRoot => Path.Combine(DataDir, "static");

    [SetUp]
    public void BuildStaticRoot()
    {
        Directory.CreateDirectory(Path.Combine(StaticRoot, "partials"));
        File.WriteAllText(Path.Combine(StaticRoot, "control_plane.html"), """
            <!DOCTYPE html>
            <html>
            <!-- partial: control_head.html -->
            <body><!-- partial: control_body.html --></body>
            </html>
            """);
        File.WriteAllText(Path.Combine(StaticRoot, "partials", "control_head.html"), "<head/>");
        File.WriteAllText(Path.Combine(StaticRoot, "partials", "control_body.html"), "body!");
        File.WriteAllText(Path.Combine(StaticRoot, "app.js"), "// client");
    }

    [Test]
    public void Render_substitutes_every_partial_marker()
    {
        var html = ShellRenderer.RenderIndex(StaticRoot);

        Assert.That(html, Does.Not.Contain("<!-- partial:"));
        Assert.That(html, Does.Contain("<head/>"));
        Assert.That(html, Does.Contain("body!"));
    }

    [Test]
    public void Render_rejects_a_traversal_partial_name()
    {
        File.WriteAllText(Path.Combine(StaticRoot, "control_plane.html"),
            "<!-- partial: ../secret.html -->");

        Assert.Throws<InvalidOperationException>(
            () => ShellRenderer.RenderIndex(StaticRoot));
    }

    [Test]
    public void Render_fails_on_a_missing_partial()
    {
        File.WriteAllText(Path.Combine(StaticRoot, "control_plane.html"),
            "<!-- partial: nope.html -->");

        Assert.Throws<InvalidOperationException>(
            () => ShellRenderer.RenderIndex(StaticRoot));
    }

    [Test]
    public void Resolve_returns_files_inside_the_static_root()
    {
        var resolved = ShellRenderer.ResolveStaticFile(StaticRoot, "app.js");

        Assert.That(resolved, Is.EqualTo(Path.Combine(StaticRoot, "app.js")));
    }

    [TestCase("../secret.txt")]
    [TestCase("partials/../../secret.txt")]
    [TestCase("nope.js")]
    [TestCase("")]
    public void Resolve_rejects_traversal_missing_files_and_empty_paths(string relativePath)
    {
        Assert.That(ShellRenderer.ResolveStaticFile(StaticRoot, relativePath), Is.Null);
    }

    [TestCase("index.html", "text/html; charset=utf-8")]
    [TestCase("app.css", "text/css; charset=utf-8")]
    [TestCase("app.js", "application/javascript; charset=utf-8")]
    [TestCase("unknown", "application/octet-stream")]
    public void Content_type_is_guessed_from_the_extension(string path, string expected)
    {
        Assert.That(ShellRenderer.GuessContentType(path), Is.EqualTo(expected));
    }
}