using System.Diagnostics;
using System.Net.NetworkInformation;
using System.Net.Sockets;
using System.Text;
using System.Text.RegularExpressions;

namespace ControlPlane.ContractTests;

/// <summary>
/// Boots the PYTHON control plane for a parity run: one
/// ``python -m ralphman.control_plane`` process on a free port with a
/// fresh temp data dir. The C# fixture (ControlPlaneHostFixture) owns
/// the equivalent for the default run; CP_BASE_URL=python selects this
/// one. Supervision stubbing differs per target: the C# host spawns the
/// stub through its CONTROL_PLANE_STUB_SPAWN seam, while the Python
/// plane (left untouched by the migration) gets the stub through the
/// entry's ``launch_command`` template, which it honors wholly.
/// </summary>
public sealed partial class ControlPlanePythonLauncher
{
    private Process? Process { get; set; }

    public string BaseUrl { get; private set; } = string.Empty;

    public string DataDir { get; private set; } = string.Empty;

    public string StubSpawnPath { get; private set; } = string.Empty;

    public string StubLaunchCommand { get; private set; } = string.Empty;

    /// <summary>The repo root (found by walking up from the test binary).</summary>
    private static string RepoRoot()
    {
        for (var directory = new DirectoryInfo(AppContext.BaseDirectory);
             directory is not null;
             directory = directory.Parent)
        {
            if (Directory.Exists(Path.Combine(directory.FullName, "src", "ralphman")))
            {
                return directory.FullName;
            }
        }

        throw new InvalidOperationException(
            "Repo root not found above the test binary.");
    }

    public async Task SetUpAsync()
    {
        DataDir = Path.Combine(Path.GetTempPath(),
            "cp-parity-" + Path.GetFileName(Path.GetRandomFileName()));
        Directory.CreateDirectory(DataDir);

        // Windows: a .cmd/.bat child only runs through cmd.exe, and
        // Popen spawns batch files exactly that way. The launcher log
        // therefore records the full `cmd.exe /c <path>` argv, while the
        // C# host spawns the stub directly — the template must mirror
        // what the target plane actually spawns or the launch-log
        // contract ("launching: <argv>") diverges between targets.
        StubSpawnPath = Path.Combine(DataDir, "StubServer.cmd");
        File.Copy(StubSourcePath(), StubSpawnPath);
        // The launch_command template the Python plane shlex-splits at
        // launch time: quotes are forbidden by validation, so the path
        // is passed bare (the temp path carries no spaces). On Windows
        // the path is rewritten to forward slashes — shlex treats a
        // backslash as an escape character and would mangle a bare
        // backslashed path (cmd.exe accepts forward slashes fine).
        StubLaunchCommand = (OperatingSystem.IsWindows()
            ? "cmd.exe /c " + StubSpawnPath
            : StubSpawnPath).Replace('\\', '/');

        var port = FreePort();
        Process = new Process
        {
            StartInfo = new ProcessStartInfo("python")
            {
                UseShellExecute = false,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
                WorkingDirectory = RepoRoot(),
            },
        };
        // The Python plane resolves the registry through paths.DATA_DIR,
        // which --data-dir relocates; the src layout needs src/ on the
        // path (the env entry dies with the process).
        Process.StartInfo.Environment["PYTHONPATH"] =
            Path.Combine(RepoRoot(), "src");
        Process.StartInfo.ArgumentList.Add("-m");
        Process.StartInfo.ArgumentList.Add("ralphman.control_plane");
        Process.StartInfo.ArgumentList.Add("--host");
        Process.StartInfo.ArgumentList.Add("127.0.0.1");
        Process.StartInfo.ArgumentList.Add("--port");
        Process.StartInfo.ArgumentList.Add(port.ToString());
        Process.StartInfo.ArgumentList.Add("--data-dir");
        Process.StartInfo.ArgumentList.Add(DataDir);
        Process.Start();

        BaseUrl = $"http://127.0.0.1:{port}";
        var identity = await WaitForReadyAsync(Process, port);
        if (!identity.Contains("\"workspaces\""))
        {
            throw new InvalidOperationException(
                "The Python control plane on this port does not answer "
                + $"/api/workspaces as the registry (got: {identity}). "
                + "Another process likely owns the port.");
        }
    }

    private static string StubSourcePath()
    {
        for (var directory = new DirectoryInfo(AppContext.BaseDirectory);
             directory is not null;
             directory = directory.Parent)
        {
            var candidate = Path.Combine(directory.FullName, "StubServer.cmd");
            if (File.Exists(candidate))
            {
                return candidate;
            }
        }

        throw new InvalidOperationException("StubServer.cmd not found above the test binary.");
    }

    private static int FreePort()
    {
        // On Windows a socket can be bound with SO_REUSEADDR even while
        // another process LISTENS on the same port, so a freshly probed
        // "free" port may not actually be ours: the probe's bind
        // succeeds, the plane's bind succeeds, and requests randomly
        // reach the other listener (connection resets and hangs that
        // look like server faults). Probe, then verify nothing holds
        // the port in a listening state before handing it out.
        for (var attempt = 0; attempt < 10; attempt++)
        {
            var listener = new TcpListener(System.Net.IPAddress.Loopback, 0);
            listener.Start();
            var port = ((System.Net.IPEndPoint)listener.LocalEndpoint).Port;
            listener.Stop();
            if (!PortIsListening(port))
            {
                return port;
            }
        }

        throw new InvalidOperationException(
            "Could not find a port that is not already in a listening state.");
    }

    private static bool PortIsListening(int port)
    {
        var properties = IPGlobalProperties.GetIPGlobalProperties();
        return properties.GetActiveTcpListeners()
            .Any(endpoint => endpoint.Port == port);
    }

    private static async Task<string> WaitForReadyAsync(Process process, int port)
    {
        using var http = new HttpClient { Timeout = TimeSpan.FromSeconds(2) };
        var deadline = DateTime.UtcNow.AddSeconds(30);
        var stderr = new StringBuilder();
        process.ErrorDataReceived += (_, e) =>
        {
            if (e.Data is not null)
            {
                stderr.AppendLine(e.Data);
            }
        };
        process.OutputDataReceived += (_, _) => { };
        process.BeginErrorReadLine();
        process.BeginOutputReadLine();

        while (DateTime.UtcNow < deadline)
        {
            if (process.HasExited)
            {
                throw new InvalidOperationException(
                    $"Python control plane exited before becoming ready (exit {process.ExitCode}): {stderr}");
            }

            try
            {
                // The Python plane serves no health route by
                // construction; the registry list answering (200 with
                // the ``workspaces`` payload) proves OUR plane is up —
                // any status could come from a stranger on the port.
                var response = await http.GetAsync(
                    $"http://127.0.0.1:{port}/api/workspaces");
                if ((int)response.StatusCode == 200)
                {
                    return await response.Content.ReadAsStringAsync();
                }
            }
            catch (HttpRequestException)
            {
                // Not listening yet — keep polling.
            }

            await Task.Delay(200);
        }

        throw new TimeoutException("Python control plane did not become ready within 30s.");
    }

    public async Task TearDownAsync()
    {
        if (Process is { HasExited: false })
        {
            Process.Kill(entireProcessTree: true);
            Process.WaitForExit(5000);
        }

        Process?.Dispose();
        StubSpawnPath = string.Empty;
        StubLaunchCommand = string.Empty;
        // CP_KEEP_PARITY_DIR preserves the temp dir (and the plane's
        // server.log) for post-mortem debugging of a parity failure.
        if (DataDir.Length > 0 && Directory.Exists(DataDir)
            && Environment.GetEnvironmentVariable("CP_KEEP_PARITY_DIR") is null)
        {
            try
            {
                Directory.Delete(DataDir, recursive: true);
            }
            catch (IOException)
            {
                // Temp-dir cleanup is best-effort.
            }
        }
    }
}


