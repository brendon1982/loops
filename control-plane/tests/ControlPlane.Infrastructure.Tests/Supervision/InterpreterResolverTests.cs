using ControlPlane.Kernel.TestHarnesses.Supervision;
using ControlPlane.Infrastructure.Supervision;
using ControlPlane.Kernel.TestHarnesses.Clocks;
using ControlPlane.Kernel.TestHarnesses.Ports;
using ControlPlane.Kernel.TestHarnesses.Shell;
using ControlPlane.Kernel.TestHarnesses.Testing;
using ControlPlane.Kernel.TestHarnesses.Workspaces;

namespace ControlPlane.Infrastructure.Tests.Supervision;

/// <summary>
/// The interpreter-resolution adapters (env override + the
/// install-context discovery + the per-process cache): the override
/// wins when it points at a real file, a venv python discoverable
/// from the host's install context (the dist layout) is the self-heal
/// before the bare <c>python</c> last resort, the cache reads the
/// environment at most once, a vanished cached path re-resolves once
/// then falls back with a warning, and no real environment variable
/// is ever mutated (every case runs under a scoped restore).
/// </summary>
[TestFixture]
public class InterpreterResolverTests
{
    [Test]
    public void Env_resolver_honors_the_override_when_the_file_exists()
    {
        using var temp = TempDataDirFixture.Create();
        var interpreter = Path.Combine(temp.DataDir, "real.exe");
        File.WriteAllBytes(interpreter, []);

        var resolved = WithEnv(interpreter,
            () => ResolverAt(EmptyHostDirectory(temp)).Resolve());

        Assert.That(resolved, Is.EqualTo(interpreter));
    }

    [Test]
    public void Env_resolver_falls_back_to_python_when_nothing_resolves()
    {
        // Unset override, and an override pointing at a missing file,
        // with no venv discoverable from the host context: both settle
        // on the bare "python" name (the last resort).
        using var temp = TempDataDirFixture.Create();
        var missing = Path.Combine(Path.GetTempPath(), "definitely-missing-" +
            Path.GetRandomFileName() + ".exe");

        Assert.Multiple(() =>
        {
            Assert.That(WithEnv(null,
                () => ResolverAt(EmptyHostDirectory(temp)).Resolve()),
                Is.EqualTo("python"));
            Assert.That(WithEnv(missing,
                () => ResolverAt(EmptyHostDirectory(temp)).Resolve()),
                Is.EqualTo("python"));
        });
    }

    [Test]
    public void Resolver_discovers_the_dist_venv_before_the_bare_fallback()
    {
        // The stub-machine self-heal: no override, but a dist layout
        // with a real venv python under the host directory's parent.
        using var temp = TempDataDirFixture.Create();
        var hostDirectory = BuildDistLayout(temp.DataDir);

        var resolution = WithEnv(null,
            () => ResolverAt(hostDirectory).ResolveDetailed());

        Assert.Multiple(() =>
        {
            Assert.That(resolution.Value,
                Is.EqualTo(Path.Combine(temp.DataDir, ".venv", "Scripts", "python.exe")));
            Assert.That(resolution.Source, Is.EqualTo(InterpreterSource.Discovered));
        });
    }

    [Test]
    public void Resolver_never_returns_the_stub_name_when_a_venv_is_discoverable()
    {
        // The regression this step closes: the bare "python" name on a
        // stub machine forks into an untracked process. Whenever a real
        // interpreter is discoverable in the host context, the resolved
        // value must be a real file path — never the bare name.
        using var temp = TempDataDirFixture.Create();
        var hostDirectory = BuildDistLayout(temp.DataDir);

        var resolved = WithEnv(null,
            () => ResolverAt(hostDirectory).Resolve());

        Assert.Multiple(() =>
        {
            Assert.That(resolved, Does.Not.EqualTo(
                EnvPythonInterpreterResolver.FallbackInterpreter));
            Assert.That(File.Exists(resolved), Is.True);
        });
    }

    [Test]
    public void Resolver_reports_the_override_source_when_the_override_wins()
    {
        using var temp = TempDataDirFixture.Create();
        var hostDirectory = BuildDistLayout(temp.DataDir);
        var interpreter = Path.Combine(temp.DataDir, "explicit.exe");
        File.WriteAllBytes(interpreter, []);

        var resolution = WithEnv(interpreter,
            () => ResolverAt(hostDirectory).ResolveDetailed());

        Assert.Multiple(() =>
        {
            Assert.That(resolution.Value, Is.EqualTo(interpreter));
            Assert.That(resolution.Source, Is.EqualTo(InterpreterSource.Override));
        });
    }

    [Test]
    public void Cached_resolver_reads_the_environment_at_most_once()
    {
        using var temp = TempDataDirFixture.Create();
        var first = Path.Combine(temp.DataDir, "first.exe");
        var second = Path.Combine(temp.DataDir, "second.exe");
        File.WriteAllBytes(first, []);
        File.WriteAllBytes(second, []);

        var resolver = new CachedInterpreterResolver(new SupervisionFakes.FakeLog(),
            () => EmptyHostDirectory(temp));
        string initial = null!, underSecond = null!;
        ScopedWithEnv(first, () => initial = resolver.Resolve());
        // A later environment change is ignored: the resolution is
        // startup work for a long-lived host process.
        ScopedWithEnv(second, () => underSecond = resolver.Resolve());
        var resolved = new[] { initial, underSecond };

        Assert.Multiple(() =>
        {
            Assert.That(resolved[0], Is.EqualTo(first));
            Assert.That(resolved[1], Is.EqualTo(first));
        });
    }

    [Test]
    public void Cached_resolver_re_resolves_once_then_stays_on_the_fallback_silently()
    {
        using var temp = TempDataDirFixture.Create();
        var interpreter = Path.Combine(temp.DataDir, "gone.exe");
        File.WriteAllBytes(interpreter, []);
        var log = new SupervisionFakes.FakeLog();
        var resolver = new CachedInterpreterResolver(log,
            () => EmptyHostDirectory(temp));

        string first = null!, second = null!, third = null!;
        ScopedWithEnv(interpreter, () =>
        {
            first = resolver.Resolve();
            // The cached path vanishes from under the host.
            File.Delete(interpreter);
            second = resolver.Resolve();
            third = resolver.Resolve();
        });
        var resolutions = new[] { first, second, third };

        Assert.Multiple(() =>
        {
            // First resolve: the override. Second: re-resolved (the
            // override file is gone, so the fallback — the re-resolve
            // itself IS the recovery, so it stays silent). Third:
            // the fallback is missing too, so the one-time warning
            // names the fallback name and the value settles.
            Assert.That(resolutions[0], Is.EqualTo(interpreter));
            Assert.That(resolutions[1], Is.EqualTo("python"));
            Assert.That(resolutions[2], Is.EqualTo("python"));
            Assert.That(log.HasWarningContaining("python"), Is.True);
            Assert.That(log.Records.Count(r => r.Level == "warning"), Is.EqualTo(1));
        });
    }

    private const string OverrideVariable = "RALPHMAN_PYTHON";

    private static T WithEnv<T>(string? value, Func<T> action)
    {
        var previous = Environment.GetEnvironmentVariable(OverrideVariable);
        try
        {
            Environment.SetEnvironmentVariable(OverrideVariable, value);
            return action();
        }
        finally
        {
            Environment.SetEnvironmentVariable(OverrideVariable, previous);
        }
    }

    /// <summary>Runs a block with the override set, then restored —
    /// for blocks that resolve more than once under one value.</summary>
    private static void ScopedWithEnv(string? value, Action action)
    {
        var previous = Environment.GetEnvironmentVariable(OverrideVariable);
        try
        {
            Environment.SetEnvironmentVariable(OverrideVariable, value);
            action();
        }
        finally
        {
            Environment.SetEnvironmentVariable(OverrideVariable, previous);
        }
    }

    /// <summary>Builds the dist layout under <paramref name="distRoot"/>:
    /// the host directory at <c>&lt;dist&gt;\control-plane\</c> and a fake
    /// venv python at <c>&lt;dist&gt;\.venv\Scripts\python.exe</c>; returns
    /// the host directory (the discovery's starting point).</summary>
    private static string BuildDistLayout(string distRoot)
    {
        var hostDirectory = Directory.CreateDirectory(
            Path.Combine(distRoot, "control-plane")).FullName;
        var venvScripts = Directory.CreateDirectory(
            Path.Combine(distRoot, ".venv", "Scripts"));
        File.WriteAllBytes(Path.Combine(venvScripts.FullName, "python.exe"), []);
        return hostDirectory;
    }

    /// <summary>A resolver whose discovery starts at
    /// <paramref name="hostDirectory"/> (never the real install).</summary>
    private static EnvPythonInterpreterResolver ResolverAt(string hostDirectory) =>
        new() { HostDirectoryProvider = () => hostDirectory };

    /// <summary>A host directory with no venv in reach: the empty
    /// grandchild the discovery walks past without finding one.</summary>
    private static string EmptyHostDirectory(TempDataDirFixture temp) =>
        Directory.CreateDirectory(Path.Combine(temp.DataDir, "a", "b")).FullName;
}
