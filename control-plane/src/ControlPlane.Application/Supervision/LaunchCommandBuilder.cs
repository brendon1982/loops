namespace ControlPlane.Application.Supervision;

/// <summary>
/// The derived argv that launches one workspace server from a registry
/// entry (ported intent from the Python <c>derive_launch_command</c>,
/// with the settled divergence: the entry's <c>launch_command</c>
/// registry field is NEVER consulted for launching — the C# plane
/// validates and stores it for schema parity, and the supervisor
/// warns about a declared value at launch time instead of honoring
/// it).
///
/// Derived command: <c>python &lt;server.py&gt; --root &lt;workspace
/// directory&gt; --data-dir &lt;data dir&gt; --port &lt;port&gt;</c>. The
/// server script comes from the entry's <c>dist_dir</c> when set, else
/// from the control plane's own checkout (the host resolves it — see
/// <see cref="InstanceSupervisor"/>). When the control plane's bound
/// address is known the command also passes
/// <c>--control-plane-url &lt;base&gt;/api/workspaces/&lt;entry-id&gt;</c>;
/// when unavailable the flag is omitted (graceful).
///
/// The derived command deliberately does NOT pass <c>--instance</c>:
/// the instance flag suffixes the data-dir filenames
/// (settings/chats/board/log), and each workspace owns one data
/// location whose files carry the default unsuffixed names —
/// injecting the entry name would make the launched server look for
/// <c>settings-&lt;name&gt;.json</c> &amp; co. and boot into an empty
/// state. The flag stays on server.py for manual and testing use.
/// </summary>
public static class LaunchCommandBuilder
{
    /// <summary>
    /// The directory holding the server.py for one launch: the
    /// entry's dist location when set, else the control plane's own
    /// checkout (under the repo's src layout the server package lives
    /// at <c>src/ralphman/</c>).
    /// </summary>
    public static string ResolveServerDirectory(string distDir, string defaultServerDirectory) =>
        string.IsNullOrWhiteSpace(distDir) ? defaultServerDirectory : distDir.Trim();

    public static IReadOnlyList<string> Build(
        string id,
        string workspaceDirectory,
        string dataDir,
        long port,
        string serverDirectory,
        string? controlPlaneBase)
    {
        var serverPy = Path.Combine(serverDirectory, "server.py");
        var argv = new List<string>
        {
            "python", serverPy,
            "--root", workspaceDirectory,
            "--data-dir", dataDir,
            "--port", port.ToString(System.Globalization.CultureInfo.InvariantCulture),
        };

        var trimmedBase = (controlPlaneBase ?? string.Empty).Trim().TrimEnd('/');
        if (trimmedBase.Length > 0)
        {
            argv.Add("--control-plane-url");
            argv.Add($"{trimmedBase}/api/workspaces/{id}");
        }

        return argv;
    }
}
