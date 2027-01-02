using ControlPlane.Infrastructure.Shell;
using ControlPlane.Kernel.TestHarnesses.Clocks;
using ControlPlane.Kernel.TestHarnesses.Ports;
using ControlPlane.Kernel.TestHarnesses.Shell;
using ControlPlane.Kernel.TestHarnesses.Supervision;
using ControlPlane.Kernel.TestHarnesses.Testing;
using ControlPlane.Kernel.TestHarnesses.Workspaces;

namespace ControlPlane.Infrastructure.Tests.Shell;

/// <summary>
/// The shell assembly and static-file resolution: partial markers are
/// substituted from <c>partials/</c>, traversal names are rejected,
/// and static paths outside the static root never resolve. Each test
/// builds its own static-root fixture.
/// </summary>
[TestFixture]
public class ShellRendererTests
{
    [Test]
    public void Render_substitutes_every_partial_marker()
    {
        using var fx = StaticRootFixture.Create();

        var html = ShellRenderer.RenderIndex(fx.StaticRoot);

        Assert.That(html, Does.Not.Contain("<!-- partial:"));
        Assert.That(html, Does.Contain("<head/>"));
        Assert.That(html, Does.Contain("body!"));
    }

    [Test]
    public void Render_rejects_a_traversal_partial_name()
    {
        using var fx = StaticRootFixture.Create();
        File.WriteAllText(Path.Combine(fx.StaticRoot, "control_plane.html"),
            "<!-- partial: ../secret.html -->");

        Assert.Throws<InvalidOperationException>(
            () => ShellRenderer.RenderIndex(fx.StaticRoot));
    }

    [Test]
    public void Render_fails_on_a_missing_partial()
    {
        using var fx = StaticRootFixture.Create();
        File.WriteAllText(Path.Combine(fx.StaticRoot, "control_plane.html"),
            "<!-- partial: nope.html -->");

        Assert.Throws<InvalidOperationException>(
            () => ShellRenderer.RenderIndex(fx.StaticRoot));
    }

    [Test]
    public void Resolve_returns_files_inside_the_static_root()
    {
        using var fx = StaticRootFixture.Create();

        var resolved = ShellRenderer.ResolveStaticFile(fx.StaticRoot, "app.js");

        Assert.That(resolved, Is.EqualTo(Path.Combine(fx.StaticRoot, "app.js")));
    }

    [TestCase("../secret.txt")]
    [TestCase("partials/../../secret.txt")]
    [TestCase("nope.js")]
    [TestCase("")]
    public void Resolve_rejects_traversal_missing_files_and_empty_paths(string relativePath)
    {
        using var fx = StaticRootFixture.Create();

        Assert.That(ShellRenderer.ResolveStaticFile(fx.StaticRoot, relativePath), Is.Null);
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
