using ControlPlane.Host.Registration;
using ControlPlane.Infrastructure.Supervision;
using ControlPlane.Kernel.TestHarnesses.Supervision;
using ControlPlane.Kernel.TestHarnesses.Clocks;
using ControlPlane.Kernel.TestHarnesses.Ports;
using ControlPlane.Kernel.TestHarnesses.Shell;
using ControlPlane.Kernel.TestHarnesses.Testing;
using ControlPlane.Kernel.TestHarnesses.Workspaces;

namespace ControlPlane.Host.Tests;

/// <summary>
/// The startup decision log: the host records which interpreter the
/// plane launches workspaces with and which step picked it, exactly
/// once per composition (the host composes the resolver once per
/// process) — never on every launch. A bare-name resolution (no real
/// interpreter discoverable) additionally warns that the launch would
/// track a stub pid on a stub machine.
/// </summary>
[TestFixture]
public class StartupInterpreterDecisionTests
{
    [Test]
    public void The_decision_is_logged_once_with_the_chosen_interpreter_and_source()
    {
        using var temp = TempDataDirFixture.Create();
        var distRoot = Directory.CreateDirectory(
            Path.Combine(temp.DataDir, "dist")).FullName;
        var hostDirectory = Directory.CreateDirectory(
            Path.Combine(distRoot, "control-plane")).FullName;
        var venvPython = Path.Combine(distRoot, ".venv", "Scripts", "python.exe");
        Directory.CreateDirectory(Path.GetDirectoryName(venvPython)!);
        File.WriteAllBytes(venvPython, []);

        var log = new SupervisionFakes.FakeLog();
        string resolved = null!;
        ScopedWithEnv(null, () =>
        {
            // One composition (one instance), then repeated launches' resolves.
            var resolver = ResolverOver(hostDirectory, log);
            resolved = resolver.Resolve();
            resolver.Resolve();
            resolver.Resolve();
        });

        Assert.Multiple(() =>
        {
            Assert.That(resolved, Is.EqualTo(venvPython));
            // The decision is logged once at composition, not per resolve.
            Assert.That(log.Records.Count(r =>
                r.Level == "information" && r.Message.Contains(venvPython)
                && r.Message.Contains("Discovered")), Is.EqualTo(1));
        });
    }

    [Test]
    public void The_bare_fallback_resolution_warns_that_the_stub_would_be_untracked()
    {
        using var temp = TempDataDirFixture.Create();
        var hostDirectory = Directory.CreateDirectory(
            Path.Combine(temp.DataDir, "a", "b")).FullName;

        var log = new SupervisionFakes.FakeLog();
        ScopedWithEnv(null, () => ResolverOver(hostDirectory, log).Resolve());

        Assert.Multiple(() =>
        {
            Assert.That(log.HasWarningContaining(OverrideVariable), Is.True);
            Assert.That(log.Records.Any(r => r.Level == "warning"
                && r.Message.Contains("python")), Is.True);
        });
    }

    private const string OverrideVariable = "RALPHMAN_PYTHON";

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

    private static StartupInterpreterDecision ResolverOver(
        string hostDirectory, SupervisionFakes.FakeLog log) =>
        new(new CachedInterpreterResolver(log, () => hostDirectory), log);
}
