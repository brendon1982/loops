using ControlPlane.Application.Workspaces;

namespace ControlPlane.Application.Peers;

/// <summary>
/// The path-existence seam the drift check goes through (the Python
/// module's injectable <c>exists</c> predicate, defaulting to the
/// filesystem). Tests inject a scripted set and never touch the real
/// filesystem outside their temp dirs.
/// </summary>
public interface IDirectoryExists
{
    bool Exists(string path);
}

/// <summary>
/// One entry's drift report: <c>{workspace_id, name, verdict,
/// findings, checked}</c>. <c>findings</c> is empty exactly when the
/// verdict is <c>ok</c>; <c>checked</c> maps every path field to the
/// declared (trimmed) value.
/// </summary>
public sealed record DriftReport(
    string WorkspaceId,
    string Name,
    string Verdict,
    IReadOnlyList<string> Findings,
    IReadOnlyDictionary<string, string> Checked);

/// <summary>
/// The registry-wide aggregate: <c>{verdict, checked, entries}</c> —
/// one per-entry report in input order; the aggregate verdict is
/// <c>drift</c> iff any entry drifted.
/// </summary>
public sealed record DriftRegistryReport(
    string Verdict,
    int Checked,
    IReadOnlyList<DriftReport> Entries);

/// <summary>
/// The drift check (the C# twin of the Python
/// <c>registry/drift.py</c>): a registry entry's declared layout
/// versus the real filesystem. Deliberately conservative:
/// <c>workspace_directory</c> and <c>data_dir</c> must be non-empty,
/// absolute, and existing; <c>dist_dir</c> and <c>worktree_root</c>
/// are checked only when set. The verdict is <c>ok</c> when there are
/// no findings, else <c>drift</c>.
///
/// Documented divergence: the Python check also flags an unparseable
/// <c>launch_command</c> template (shlex). The C# plane never parses
/// that field (it is validated and stored for schema parity but
/// ignored — AGENTS.md "Migration hygiene"), so it omits that finding.
/// </summary>
public static class DriftChecker
{
    /// <summary>The fields whose declared value must be an existing directory.</summary>
    private static readonly string[] RequiredPathFields = ["workspace_directory", "data_dir"];

    /// <summary>The optional fields that must be existing directories when set.</summary>
    private static readonly string[] OptionalPathFields = ["dist_dir", "worktree_root"];

    public static DriftReport CheckEntry(WorkspaceEntry entry, IDirectoryExists exists)
    {
        var findings = new List<string>();
        var checkedPaths = new Dictionary<string, string>();
        foreach (var field in RequiredPathFields)
        {
            CheckPath(Declared(entry, field), field, checkedPaths, findings, exists, required: true);
        }

        foreach (var field in OptionalPathFields)
        {
            CheckPath(Declared(entry, field), field, checkedPaths, findings, exists, required: false);
        }

        return new DriftReport(
            entry.Id,
            entry.Name,
            findings.Count == 0 ? "ok" : "drift",
            findings,
            checkedPaths);
    }

    /// <summary>
    /// Every entry's report in input order, plus the aggregate verdict.
    /// </summary>
    public static DriftRegistryReport CheckRegistry(
        IReadOnlyList<WorkspaceEntry> entries, IDirectoryExists exists)
    {
        var reports = entries.Select(entry => CheckEntry(entry, exists)).ToList();
        var drifted = reports.Any(report => report.Verdict != "ok");
        return new DriftRegistryReport(drifted ? "drift" : "ok", reports.Count, reports);
    }

    private static string Declared(WorkspaceEntry entry, string field) => field switch
    {
        "workspace_directory" => (entry.WorkspaceDirectory ?? string.Empty).Trim(),
        "data_dir" => (entry.DataDir ?? string.Empty).Trim(),
        "dist_dir" => (entry.DistDir ?? string.Empty).Trim(),
        "worktree_root" => (entry.WorktreeRoot ?? string.Empty).Trim(),
        _ => throw new ArgumentException($"Unknown drift field: {field}", nameof(field)),
    };

    private static void CheckPath(
        string path, string field,
        IDictionary<string, string> checkedPaths, ICollection<string> findings,
        IDirectoryExists exists, bool required)
    {
        checkedPaths[field] = path;
        if (path.Length == 0)
        {
            if (required)
            {
                findings.Add($"{field} is empty.");
            }

            return; // unset optional is a legal state (a derived default applies)
        }

        if (!Path.IsPathRooted(path))
        {
            findings.Add($"{field} is not an absolute path: {path}");
            return;
        }

        if (!exists.Exists(path))
        {
            findings.Add($"{field} does not exist on disk: {path}");
        }
    }
}