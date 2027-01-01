using System.Text.RegularExpressions;
using ControlPlane.Application.Workspaces;

namespace ControlPlane.Application.Peers;

/// <summary>
/// The platform's application-data root directory (the seam the Python
/// <c>defaults.platform_app_data_root</c> resolves internally).
/// Production is <see cref="PlatformAppDataRoot"/>; tests inject a
/// temp dir and never touch the real user profile.
/// </summary>
public interface IAppDataRootResolver
{
    string Resolve();
}

/// <summary>
/// The best-effort OS availability probe for one candidate port (the
/// Python <c>defaults.probe_port_free</c>): the loopback bind that
/// decides whether a scan port is actually free. Production is
/// <see cref="LoopbackPortProbe"/>; tests inject a fake.
/// </summary>
public interface IPortProbe
{
    /// <summary>
    /// <c>true</c> only when the bind succeeds; any OS failure means
    /// "skip this port", never a hard error. Implementations never
    /// raise.
    /// </summary>
    bool IsFree(int port);
}

/// <summary>
/// Create-time default resolution (the C# twin of the Python
/// <c>registry/defaults.py</c>): the omitted <c>data_dir</c> and
/// <c>port</c> of a new entry. Resolution happens at create time only
/// — updates and explicit values are untouched — and the resolved
/// values flow through the normal validation and are stored like any
/// explicit value. The directory is NOT created: resolution is pure
/// computation; the workspace server creates it when it first runs.
/// </summary>
public sealed class WorkspaceDefaults
{
    /// <summary>The first port the scan tries.</summary>
    public const int PortScanBase = 8000;

    /// <summary>The scan's upper bound: the valid TCP port range ends here.</summary>
    public const int PortScanLimit = 65535;

    /// <summary>The application-name segment under the root.</summary>
    public const string AppSegment = "RalphMan";

    /// <summary>The per-workspace segment under the application segment.</summary>
    public const string WorkspacesSegment = "workspaces";

    /// <summary>The slug fallback for an empty basename (a drive root).</summary>
    public const string EmptySlug = "root";

    /// <summary>Anything that is not a lowercase letter or digit becomes <c>-</c>.</summary>
    private static readonly Regex NonAlphanumeric = new("[^a-z0-9]+", RegexOptions.Compiled);

    private readonly IAppDataRootResolver _appDataRoot;
    private readonly IPortProbe _portProbe;

    public WorkspaceDefaults(IAppDataRootResolver appDataRoot, IPortProbe portProbe)
    {
        _appDataRoot = appDataRoot;
        _portProbe = portProbe;
    }

    /// <summary>
    /// The registry slug for one workspace directory: the basename
    /// (trailing separators stripped so a directory path like
    /// <c>C:\ws\</c> still slugs as <c>ws</c>), lowercased with runs of
    /// non-alphanumerics collapsed to <c>-</c>; an empty result (a
    /// drive root) falls back to <c>root</c>.
    /// </summary>
    public string WorkspaceSlug(string? workspaceDirectory)
    {
        var path = (workspaceDirectory ?? string.Empty).Trim().TrimEnd('\\', '/');
        var basename = Path.GetFileName(path);
        if (basename.Length == 0)
        {
            basename = path;
        }

        // Python's os.path.basename splits on BOTH separators, so a
        // Windows drive root ("C:\" strips to "C:", whose basename is
        // empty and falls back to the path) slugs the drive letter —
        // the .NET filename helper splits on one separator only.
        var lastSeparator = basename.LastIndexOfAny(['\\', '/']);
        if (lastSeparator >= 0)
        {
            basename = basename[(lastSeparator + 1)..];
        }

        var slug = NonAlphanumeric.Replace(basename.ToLowerInvariant(), "-");
        return slug.Length == 0 ? EmptySlug : slug;
    }

    /// <summary>
    /// The data location for one workspace directory:
    /// <c>&lt;platform application-data root&gt;/RalphMan/
    /// workspaces/&lt;slug&gt;</c>. A candidate that collides
    /// (case-fold-compared, the normcase equivalent) with one of
    /// <paramref name="existingDataDirs"/> gets a deterministic
    /// <c>-2</c>/<c>-3</c>/... suffix until unique.
    /// </summary>
    public string DefaultDataDir(string? workspaceDirectory, IEnumerable<string> existingDataDirs)
    {
        var baseDir = Path.Combine(
            _appDataRoot.Resolve(), AppSegment, WorkspacesSegment, WorkspaceSlug(workspaceDirectory));
        baseDir = Normalize(baseDir);
        var taken = existingDataDirs.Select(Normalize).ToHashSet(StringComparer.OrdinalIgnoreCase);
        var candidate = baseDir;
        var suffix = 2;
        while (taken.Contains(candidate))
        {
            candidate = $"{baseDir}-{suffix}";
            suffix++;
        }

        return candidate;
    }

    /// <summary>
    /// The port for a new entry: the smallest integer in
    /// <c>[PortScanBase, PortScanLimit]</c> that both no registry entry
    /// claims and passes <see cref="IPortProbe"/>. A registry-claimed
    /// port is skipped WITHOUT consulting the probe. A range dense
    /// enough to exhaust the scan raises <see cref="RegistryValidationError"/>
    /// (the route layer maps it to 400) instead of looping.
    /// </summary>
    public long DefaultPort(IEnumerable<long> existingPorts)
    {
        var taken = existingPorts.ToHashSet();
        for (var port = PortScanBase; port <= PortScanLimit; port++)
        {
            if (taken.Contains(port))
            {
                continue;
            }

            if (_portProbe.IsFree(port))
            {
                return port;
            }
        }

        throw new RegistryValidationError(
            $"no free port between {PortScanBase} and {PortScanLimit} for a new workspace");
    }

    /// <summary>
    /// os.path.normpath on the host platform (the same collapse the
    /// store's validation applies; a resolved data dir must be stored
    /// in the normalized form the Python plane stores). The Windows
    /// drive prefix survives the collapse ("C:\a\b" normalizes, it is
    /// not stripped to "a\b" the way a bare segment split would).
    /// </summary>
    internal static string Normalize(string path)
    {
        var prefix = string.Empty;
        var body = path;
        if (OperatingSystem.IsWindows() && path.Length >= 2 && path[1] == ':'
            && char.IsLetter(path[0]))
        {
            prefix = path[..2]; // "C:" — the drive root, as given
            body = path[2..];
        }

        var joined = string.Join(Path.DirectorySeparatorChar, NormalizeSegments(body));
        if (joined.Length == 0)
        {
            return prefix;
        }

        // The drive prefix carries no separator of its own ("C:"), so
        // one is restored between it and the first segment — os.path.
        // normpath("C:\\Users\\x") keeps "C:\Users\x".
        return prefix.Length == 0
            ? joined
            : prefix + Path.DirectorySeparatorChar + joined;
    }

    private static IEnumerable<string> NormalizeSegments(string path)
    {
        var parts = new List<string>();
        foreach (var segment in path.Split(['\\', '/']))
        {
            if (segment is "" or ".")
            {
                continue;
            }

            if (segment == "..")
            {
                if (parts.Count > 0 && parts[^1] != "..")
                {
                    parts.RemoveAt(parts.Count - 1);
                }
                else
                {
                    parts.Add("..");
                }
            }
            else
            {
                parts.Add(segment);
            }
        }

        return parts;
    }
}
