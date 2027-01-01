using System.Text.RegularExpressions;

namespace ControlPlane.Application.Workspaces;

/// <summary>
/// One registry entry: the full row shape the API serves (snake_case
/// on the wire; the host maps names). Field names mirror the
/// <c>workspaces</c> table of the registry schema.
/// </summary>
public sealed record WorkspaceEntry(
    string Id,
    string Name,
    string WorkspaceDirectory,
    string DataDir,
    string WorktreeRoot,
    string DistDir,
    string LaunchCommand,
    long Port,
    double Created,
    double Updated);

/// <summary>
/// The validated, normalized field values of one entry (everything
/// except the store-owned id and timestamps).
/// </summary>
public sealed record ValidatedWorkspace(
    string Name,
    string WorkspaceDirectory,
    string DataDir,
    string WorktreeRoot,
    string DistDir,
    string LaunchCommand,
    long Port);

/// <summary>
/// The update request's fields before merging: <c>null</c> on a field
/// means "leave unchanged"; <c>""</c> on worktree_root/dist_dir/
/// launch_command is an explicit reset value, not "unchanged".
/// </summary>
public sealed record WorkspacePatch(
    string? Name,
    string? WorkspaceDirectory,
    string? DataDir,
    string? WorktreeRoot,
    string? DistDir,
    string? LaunchCommand,
    long? Port);

/// <summary>
/// The entry's field validation rules (ported from the Python store's
/// <c>_validate</c>): normalization plus every value check EXCEPT
/// uniqueness — collisions are the repository's job so the use case
/// controls what the uniqueness check excludes (the entry being
/// updated). Every failure is a <see cref="RegistryValidationError"/>
/// carrying the same message the Python plane returns (400).
/// </summary>
public static class WorkspaceFields
{
    /// <summary>Registry entry ids: uuid4 hex, 32 lowercase characters.</summary>
    private static readonly Regex IdPattern = new("^[0-9a-f]{32}$", RegexOptions.Compiled);

    public const long MinPort = 1;
    public const long MaxPort = 65535;

    /// <summary>
    /// Validates one id used on a lookup path. A malformed id is
    /// "not found", never a bad request — the endpoint answers 404.
    /// </summary>
    public static string ValidateId(string? workspaceId)
    {
        var trimmed = (workspaceId ?? string.Empty).Trim();
        if (!IdPattern.IsMatch(trimmed))
        {
            throw new WorkspaceNotFoundError($"Workspace not found: {workspaceId}");
        }

        return trimmed;
    }

    /// <summary>
    /// Validates and normalizes the seven request-controllable fields
    /// (order of checks mirrors the Python store).
    /// </summary>
    public static ValidatedWorkspace Validate(
        string? name,
        string? workspaceDirectory,
        string? dataDir,
        string? worktreeRoot,
        string? distDir,
        string? launchCommand,
        long? port)
    {
        if (string.IsNullOrWhiteSpace(name))
        {
            throw new RegistryValidationError("name must be a non-empty string.");
        }

        var normalizedWorkspaceDirectory = ValidatePath(workspaceDirectory, "workspace_directory");
        var normalizedDataDir = ValidatePath(dataDir, "data_dir");
        var normalizedWorktreeRoot = NormalizeOptionalPath(worktreeRoot, "worktree_root");
        var normalizedDistDir = NormalizeOptionalPath(distDir, "dist_dir");
        var normalizedLaunchCommand = NormalizeLaunchCommand(launchCommand);
        var normalizedPort = ValidatePort(port);

        return new ValidatedWorkspace(
            name.Trim(),
            normalizedWorkspaceDirectory,
            normalizedDataDir,
            normalizedWorktreeRoot,
            normalizedDistDir,
            normalizedLaunchCommand,
            normalizedPort);
    }

    private static string NormalizeSeparators(string path)
    {
        // os.path.normpath semantics (per platform, matching what the
        // Python store stores and serves back): collapse repeated
        // separators, drop "." segments, resolve ".." lexically, and
        // strip trailing separators. Windows joins segments with
        // backslashes and keeps a leading drive root ("C:\\x"); a
        // drive-less path ("/tmp/x") normalizes to "\\tmp\\x". POSIX
        // keeps the leading "/" and joins with "/".
        var slashCount = 0;
        while (slashCount < path.Length && path[slashCount] == '\\')
        {
            slashCount++;
        }
        var isUnc = OperatingSystem.IsWindows() && slashCount >= 2;

        string prefix = string.Empty;
        var body = path;
        if (isUnc)
        {
            var cut = path.IndexOfAny(new[] { '/', '\\' }, 2);
            prefix = cut < 0 ? path : path[..cut];
            body = cut < 0 ? string.Empty : path[cut..];
        }
        else if (OperatingSystem.IsWindows() && Regex.IsMatch(body, @"^[A-Za-z]:"))
        {
            prefix = path[..1]; // the drive root, as given ("C:")
            body = path[1..];
        }

        var parts = new List<string>();
        foreach (var segment in body.Split('\\', '/'))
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

        var separator = OperatingSystem.IsWindows() ? "\\" : "/";
        var joined = string.Join(separator, parts);
        if (prefix.Length == 0 && path.StartsWith('/'))
        {
            return "/" + joined;
        }
        return prefix + joined;
    }

    private static string ValidatePath(string? value, string field)
    {
        if (string.IsNullOrWhiteSpace(value))
        {
            throw new RegistryValidationError($"{field} must be a non-empty string.");
        }

        var trimmed = value.Trim();
        if (!Path.IsPathRooted(trimmed))
        {
            throw new RegistryValidationError($"{field} must be an absolute path, got: {trimmed}");
        }

        // os.path.normpath equivalent on the host platform: collapse
        // separators and resolve "."/"..". Path.GetFullPath would also
        // expand environment variables and prefix the device root, so
        // the collapse is done directly.
        return NormalizeSeparators(trimmed);
    }

    private static string NormalizeOptionalPath(string? value, string field)
    {
        if (string.IsNullOrWhiteSpace(value))
        {
            return string.Empty;
        }

        return ValidatePath(value, field);
    }

    private static string NormalizeLaunchCommand(string? value)
    {
        if (string.IsNullOrWhiteSpace(value))
        {
            return string.Empty;
        }

        var trimmed = value.Trim();
        // The launch template is split into argv with shell-style rules,
        // so quote characters would be re-interpreted and the stored
        // template could diverge from the spawned argv.
        if (trimmed.Contains('"') || trimmed.Contains('\''))
        {
            throw new RegistryValidationError(
                "launch_command must not contain double-quote characters.");
        }

        return trimmed;
    }

    private static long ValidatePort(long? port)
    {
        if (port is null)
        {
            throw new RegistryValidationError("port must be an integer.");
        }

        if (port < MinPort || port > MaxPort)
        {
            throw new RegistryValidationError($"port must be between {MinPort} and {MaxPort}.");
        }

        return port.Value;
    }

}
