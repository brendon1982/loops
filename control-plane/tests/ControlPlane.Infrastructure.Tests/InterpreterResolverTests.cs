using ControlPlane.Kernel.TestHarnesses;
using ControlPlane.Infrastructure.Supervision;
using ControlPlane.Kernel.TestHarnesses.Fixtures;

namespace ControlPlane.Infrastructure.Tests;

/// <summary>
/// The interpreter-resolution adapters (env override + the per-process
/// cache): the override wins when it points at a real file, the bare
/// <c>python</c> name is the last resort, the cache reads the
/// environment at most once, a vanished cached path re-resolves once
/// then falls back with a warning, and no real environment variable is
/// ever mutated (every case runs under a scoped restore).
/// </summary>
[TestFixture]
public class InterpreterResolverTests
{
    private const string OverrideVariable = "RALPHMAN_PYTHON";

    private static string WithEnv(string? value, Func<string> action)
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

    [Test]
    public void Env_resolver_honors_the_override_when_the_file_exists()
    {
        using var temp = TempDataDirFixture.Create();
        var interpreter = Path.Combine(temp.DataDir, "real.exe");
        File.WriteAllBytes(interpreter, []);

        var resolved = WithEnv(interpreter,
            () => new EnvPythonInterpreterResolver().Resolve());

        Assert.That(resolved, Is.EqualTo(interpreter));
    }

    [Test]
    public void Env_resolver_falls_back_to_python_when_nothing_resolves()
    {
        // Unset override, and an override pointing at a missing file:
        // both settle on the bare "python" name (the last resort).
        var missing = Path.Combine(Path.GetTempPath(), "definitely-missing-" +
            Path.GetRandomFileName() + ".exe");

        Assert.Multiple(() =>
        {
            Assert.That(WithEnv(null,
                () => new EnvPythonInterpreterResolver().Resolve()),
                Is.EqualTo("python"));
            Assert.That(WithEnv(missing,
                () => new EnvPythonInterpreterResolver().Resolve()),
                Is.EqualTo("python"));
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

        var resolver = new CachedInterpreterResolver(new SupervisionFakes.FakeLog());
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
        var resolver = new CachedInterpreterResolver(log);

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
}