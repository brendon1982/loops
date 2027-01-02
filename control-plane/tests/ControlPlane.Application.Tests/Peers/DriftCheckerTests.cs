using ControlPlane.Application.Peers;
using ControlPlane.Application.Workspaces;
using ControlPlane.Kernel.Ports;
using ControlPlane.Kernel.TestHarnesses.Clocks;
using ControlPlane.Kernel.TestHarnesses.Ports;
using ControlPlane.Kernel.TestHarnesses.Shell;
using ControlPlane.Kernel.TestHarnesses.Supervision;
using ControlPlane.Kernel.TestHarnesses.Testing;
using ControlPlane.Kernel.TestHarnesses.Workspaces;

namespace ControlPlane.Application.Tests.Peers;

/// <summary>
/// The drift check per rule, against an injected existence predicate:
/// required fields (empty / relative / missing), optional fields
/// (unchecked when unset, checked when set), the verdict/findings
/// invariant, and the registry-wide aggregate. No real filesystem is
/// touched — the predicate is scripted per test.
/// </summary>
[TestFixture]
public class DriftCheckerTests
{
    [Test]
    public void All_paths_present_is_ok_with_no_findings()
    {
        var report = DriftChecker.CheckEntry(
            Entry(), new ScriptedExists("C:/wd/alpha", "C:/data/alpha"));

        Assert.That(report.Verdict, Is.EqualTo("ok"));
        Assert.That(report.Findings, Is.Empty);
        Assert.That(report.WorkspaceId, Is.EqualTo(new string('a', 32)));
        Assert.That(report.Name, Is.EqualTo("alpha"));
        Assert.That(report.Checked["workspace_directory"], Is.EqualTo("C:/wd/alpha"));
        Assert.That(report.Checked["data_dir"], Is.EqualTo("C:/data/alpha"));
        Assert.That(report.Checked["dist_dir"], Is.EqualTo(""));
        Assert.That(report.Checked["worktree_root"], Is.EqualTo(""));
    }

    [Test]
    public void A_missing_required_directory_is_a_finding()
    {
        var report = DriftChecker.CheckEntry(
            Entry(), new ScriptedExists("C:/data/alpha"));

        Assert.That(report.Verdict, Is.EqualTo("drift"));
        Assert.That(report.Findings, Is.EqualTo(
            new[] { "workspace_directory does not exist on disk: C:/wd/alpha" }));
    }

    [Test]
    public void An_empty_required_field_is_a_finding()
    {
        var report = DriftChecker.CheckEntry(
            Entry(dataDir: ""), new ScriptedExists("C:/wd/alpha"));

        Assert.That(report.Findings, Is.EqualTo(new[] { "data_dir is empty." }));
    }

    [Test]
    public void A_relative_declared_path_is_a_finding_without_an_existence_check()
    {
        var report = DriftChecker.CheckEntry(
            Entry(workspaceDirectory: "wd/relative"), new ScriptedExists());

        Assert.That(report.Findings, Is.EqualTo(new[]
        {
            "workspace_directory is not an absolute path: wd/relative",
            "data_dir does not exist on disk: C:/data/alpha",
        }));
    }

    [Test]
    public void Unset_optional_fields_are_never_checked()
    {
        // Neither optional path exists on disk, but unset is a legal
        // state (a derived default applies) — no findings.
        var report = DriftChecker.CheckEntry(
            Entry(distDir: "", worktreeRoot: ""), new ScriptedExists("C:/wd/alpha", "C:/data/alpha"));

        Assert.That(report.Verdict, Is.EqualTo("ok"));
    }

    [Test]
    public void Set_optional_fields_are_checked_for_absoluteness_then_existence()
    {
        // dist_dir is absolute but missing; worktree_root is relative
        // (its absoluteness fails first — no existence check runs).
        var report = DriftChecker.CheckEntry(
            Entry(distDir: "C:/dist/alpha", worktreeRoot: "wt/relative"),
            new ScriptedExists("C:/wd/alpha", "C:/data/alpha",
                "C:/dist/alpha")); // dist exists; only the relative path is flagged

        Assert.That(report.Verdict, Is.EqualTo("drift"));
        Assert.That(report.Findings, Is.EqualTo(new[]
        {
            "worktree_root is not an absolute path: wt/relative",
        }));
    }

    [Test]
    public void A_set_existing_optional_field_passes()
    {
        var report = DriftChecker.CheckEntry(
            Entry(distDir: "C:/dist/alpha", worktreeRoot: "C:/wt/alpha"),
            new ScriptedExists("C:/wd/alpha", "C:/data/alpha",
                "C:/dist/alpha", "C:/wt/alpha"));

        Assert.That(report.Verdict, Is.EqualTo("ok"));
        Assert.That(report.Checked["dist_dir"], Is.EqualTo("C:/dist/alpha"));
    }

    [Test]
    public void The_registry_aggregate_counts_entries_and_aggregates_the_verdict()
    {
        var entries = new[]
        {
            Entry(),
            Entry(workspaceDirectory: "C:/wd/gone", dataDir: "C:/data/alpha"),
        };

        var report = DriftChecker.CheckRegistry(
            entries, new ScriptedExists("C:/wd/alpha", "C:/data/alpha"));

        Assert.That(report.Verdict, Is.EqualTo("drift"));
        Assert.That(report.Checked, Is.EqualTo(2));
        Assert.That(report.Entries.Select(entry => entry.Verdict),
            Is.EqualTo(new[] { "ok", "drift" }));
    }

    [Test]
    public void The_registry_aggregate_is_ok_when_every_entry_is()
    {
        var report = DriftChecker.CheckRegistry(
            new[] { Entry() }, new ScriptedExists("C:/wd/alpha", "C:/data/alpha"));

        Assert.That(report.Verdict, Is.EqualTo("ok"));
        Assert.That(report.Checked, Is.EqualTo(1));
    }

    /// <summary>Scripted existence: only the listed paths exist.</summary>
    private sealed class ScriptedExists : IDirectoryExists
    {
        private readonly HashSet<string> _existing;

        public ScriptedExists(params string[] existing) =>
            _existing = existing.ToHashSet(StringComparer.Ordinal);

        public bool Exists(string path) => _existing.Contains(path);
    }

    private static WorkspaceEntry Entry(
        string workspaceDirectory = "C:/wd/alpha",
        string dataDir = "C:/data/alpha",
        string distDir = "",
        string worktreeRoot = "") =>
        WorkspaceEntryBuilder.Create()
            .WithId(new string('a', 32))
            .WithWorkspaceDirectory(workspaceDirectory)
            .WithDataDir(dataDir)
            .WithWorktreeRoot(worktreeRoot)
            .WithDistDir(distDir)
            .Build();
}
