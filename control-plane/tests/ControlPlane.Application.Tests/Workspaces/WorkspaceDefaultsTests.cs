using ControlPlane.Application.Peers;
using ControlPlane.Application.Supervision;
using ControlPlane.Application.Workspaces;
using ControlPlane.Infrastructure.Peers;

namespace ControlPlane.Application.Tests.Workspaces;

/// <summary>
/// Create-time default resolution with every environment seam
/// injected: the app-data root is a fixed temp dir (never the real
/// user profile), the port probe is a fake (no port is ever bound).
/// Covers the slug rules, the collision disambiguator, the port scan
/// (registry-claimed skip without probing, probe-fail skip, scan
/// exhaustion), and the platform-root rule per OS.
/// </summary>
[TestFixture]
public class WorkspaceDefaultsTests
{
    [Test]
    public void The_slug_is_the_lowercased_basename_with_non_alphanumerics_collapsed()
    {
        var defaults = Defaults();

        Assert.That(defaults.WorkspaceSlug("C:/wd/My Project"), Is.EqualTo("my-project"));
        Assert.That(defaults.WorkspaceSlug("C:\\ws\\trailing\\"), Is.EqualTo("trailing"));
        Assert.That(defaults.WorkspaceSlug("C:/wd/run--of__dashes"), Is.EqualTo("run-of-dashes"));
        Assert.That(defaults.WorkspaceSlug("mixedCASE99"), Is.EqualTo("mixedcase99"));
    }

    [Test]
    public void An_empty_basename_falls_back_to_the_root_slug()
    {
        var defaults = Defaults();

        // A drive root ("C:\\") strips to "C:" (empty basename), which
        // slugs to "c-" — matching Python, where os.path.basename("C:\\")
        // is empty and the fallback path "C:" slugs to "c-". Only a
        // fully non-alphanumeric result falls back to "root".
        Assert.That(defaults.WorkspaceSlug("C:\\"), Is.EqualTo("c-"));
        Assert.That(defaults.WorkspaceSlug("///"), Is.EqualTo("root"));
        Assert.That(defaults.WorkspaceSlug(""), Is.EqualTo("root"));
    }

    [Test]
    public void The_default_data_dir_joins_the_root_with_the_convention_segments()
    {
        var root = Path.GetTempPath();
        var defaults = Defaults(appDataRoot: root);

        var resolved = defaults.DefaultDataDir("C:/wd/alpha", []);

        var expected = Path.Combine(root, "RalphMan", "workspaces", "alpha");
        Assert.That(resolved, Is.EqualTo(expected));
    }

    [Test]
    public void A_collision_gets_a_deterministic_suffix_until_unique()
    {
        var root = Path.GetTempPath();
        var defaults = Defaults(appDataRoot: root);
        var baseDir = Path.Combine(root, "RalphMan", "workspaces", "alpha");
        var taken = new[]
        {
            baseDir,
            baseDir + "-2",
            // Case-folded comparison (the normcase equivalent): this
            // entry collides with the base too.
            baseDir.ToUpperInvariant(),
        };

        var resolved = defaults.DefaultDataDir("C:/wd/alpha", taken);

        Assert.That(resolved, Is.EqualTo(baseDir + "-3"));
    }

    [Test]
    public void The_port_scan_returns_the_smallest_unclaimed_free_port()
    {
        var probe = new FakePortProbe { Busy = { 8001, 8002 } };
        var defaults = Defaults(probe);

        var port = defaults.DefaultPort([8000, 8003]);

        Assert.That(port, Is.EqualTo(8004));
        // A registry-claimed port is skipped WITHOUT consulting the
        // probe: 8000 and 8003 never reach it.
        Assert.That(probe.Probed, Does.Not.Contain(8000));
        Assert.That(probe.Probed, Does.Not.Contain(8003));
        Assert.That(probe.Probed.First(), Is.EqualTo(8001));
    }

    [Test]
    public void A_probe_failure_skips_the_port_without_raising()
    {
        var probe = new FakePortProbe { Busy = { 8000 } };
        var defaults = Defaults(probe);

        Assert.That(defaults.DefaultPort([]), Is.EqualTo(8001));
    }

    [Test]
    public void An_exhausted_scan_range_is_a_validation_error()
    {
        var probe = new FakePortProbe();
        for (var port = WorkspaceDefaults.PortScanBase;
             port <= WorkspaceDefaults.PortScanLimit; port++)
        {
            probe.Busy.Add(port);
        }

        var defaults = Defaults(probe);

        var error = Assert.Catch<RegistryValidationError>(
            () => defaults.DefaultPort([]));

        Assert.That(error, Is.Not.Null);
        Assert.That(error!.Message,
            Is.EqualTo("no free port between 8000 and 65535 for a new workspace"));
    }

    [Test]
    public void The_platform_root_follows_the_per_os_rule()
    {
        if (OperatingSystem.IsWindows())
        {
            // Windows: %APPDATA%, falling back to the home directory
            // when the variable is unset.
            var windows = new PlatformAppDataRoot(
                () => "C:/Users/test/AppData/Roaming", "C:/Users/test");
            Assert.That(windows.Resolve(), Is.EqualTo("C:/Users/test/AppData/Roaming"));
            var windowsFallback = new PlatformAppDataRoot(() => null, "C:/Users/test");
            Assert.That(windowsFallback.Resolve(), Is.EqualTo("C:/Users/test"));
        }
        else if (OperatingSystem.IsMacOS())
        {
            var mac = new PlatformAppDataRoot(null, "/Users/test");
            Assert.That(mac.Resolve(), Is.EqualTo("/Users/test/Library/Application Support"));
        }
        else
        {
            var linux = new PlatformAppDataRoot(null, "/home/test");
            Assert.That(linux.Resolve(), Is.EqualTo("/home/test/.local/share"));
        }
    }

    /// <summary>Fake probe: the scripted free/busy sets; never binds.</summary>
    private sealed class FakePortProbe : IPortProbe
    {
        /// <summary>Ports the probe reports busy (bind would fail).</summary>
        public HashSet<int> Busy { get; } = [];

        /// <summary>Every port the probe was asked about, in order.</summary>
        public List<int> Probed { get; } = [];

        public bool IsFree(int port)
        {
            Probed.Add(port);
            return !Busy.Contains(port);
        }
    }

    /// <summary>Fixed-root resolver: the real profile is never read.</summary>
    private sealed class FixedAppDataRoot : IAppDataRootResolver
    {
        private readonly string _root;

        public FixedAppDataRoot(string root) => _root = root;

        public string Resolve() => _root;
    }

    private WorkspaceDefaults Defaults(FakePortProbe? probe = null, string? appDataRoot = null) =>
        new(new FixedAppDataRoot(appDataRoot ?? "/fake/root"), probe ?? new FakePortProbe());
}