using System.Diagnostics;
using System.Net.NetworkInformation;
using System.Net.Sockets;
using System.Text;

namespace ControlPlane.ContractTests;

/// <summary>
/// Boots the control plane under test for one test case. Default: the
/// built ControlPlane.Host executable. The CP_BASE_URL environment
/// variable selects the parity target: ``python`` boots the Python
/// plane (ControlPlanePythonLauncher) on a fresh temp data dir, a URL
/// re-points every assertion at an externally booted plane (the suite
/// does not own its lifecycle or data dir).
/// </summary>
public sealed class ControlPlaneHostFixture
{
    private Process? Process { get; set; }

    private ControlPlanePythonLauncher? Python { get; set; }

    public string BaseUrl { get; private set; } = string.Empty;

    public string DataDir { get; private set; } = string.Empty;

    /// <summary>
    /// The supervision stub under the fixture's data dir (path to the
    /// .cmd stand-in). Empty when the suite targets an externally
    /// booted plane (CP_BASE_URL=&lt;url&gt;).
    /// </summary>
    public string StubSpawnPath { get; private set; } = string.Empty;

    /// <summary>
    /// The stub as a ``launch_command`` template — how the PYTHON plane
    /// (untouched by the migration) gets the stub: the plane honors the
    /// template wholly. Empty on the C# target (its stub flows through
    /// the CONTROL_PLANE_STUB_SPAWN spawn seam) and for a remote plane.
    /// </summary>
    public string StubLaunchCommand { get; private set; } = string.Empty;

    public async Task SetUpAsync()
    {
        var selection = Environment.GetEnvironmentVariable("CP_BASE_URL");
        if (!string.IsNullOrEmpty(selection)
            && !string.Equals(selection.Trim(), "python",
                StringComparison.OrdinalIgnoreCase))
        {
            BaseUrl = selection.TrimEnd('/');
            DataDir = string.Empty; // the remote plane owns its own data dir
            return;
        }

        if (string.Equals(selection?.Trim(), "python",
                StringComparison.OrdinalIgnoreCase))
        {
            Python = new ControlPlanePythonLauncher();
            await Python.SetUpAsync();
            BaseUrl = Python.BaseUrl;
            DataDir = Python.DataDir;
            StubSpawnPath = Python.StubSpawnPath;
            StubLaunchCommand = Python.StubLaunchCommand;
            return;
        }

        DataDir = Path.Combine(Path.GetTempPath(),
            "cp-contract-" + Path.GetFileName(Path.GetRandomFileName()));
        Directory.CreateDirectory(DataDir);

        // The test-only launch seam: the host spawns this stub instead
        // of the workspace server, so supervision routes are exercised
        // end-to-end without ever booting a real server.
        StubSpawnPath = Path.Combine(DataDir, "StubServer.cmd");
        File.Copy(StubSourcePath(), StubSpawnPath);

        var port = FreePort();
        var exePath = LocateHostExe();
        Process = new Process
        {
            StartInfo = new ProcessStartInfo(exePath)
            {
                UseShellExecute = false,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
                WorkingDirectory = DataDir,
            },
        };
        Process.StartInfo.ArgumentList.Add("--data-dir");
        Process.StartInfo.ArgumentList.Add(DataDir);
        Process.StartInfo.ArgumentList.Add("--port");
        Process.StartInfo.ArgumentList.Add(port.ToString());
        Process.StartInfo.Environment["CONTROL_PLANE_STUB_SPAWN"] = StubSpawnPath;
        Process.Start();

        BaseUrl = $"http://127.0.0.1:{port}";
        await WaitForReadyAsync(Process);
    }

    /// <summary>
    /// The stub script shipped with this test project (copied into
    /// the fixture's data dir per boot).
    /// </summary>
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
        var listener = new TcpListener(System.Net.IPAddress.Loopback, 0);
        listener.Start();
        var port = ((System.Net.IPEndPoint)listener.LocalEndpoint).Port;
        listener.Stop();
        return port;
    }

    private static string LocateHostExe()
    {
        var exeName = OperatingSystem.IsWindows()
            ? "ControlPlane.Host.exe"
            : "ControlPlane.Host";
        for (var directory = new DirectoryInfo(AppContext.BaseDirectory);
             directory is not null;
             directory = directory.Parent)
        {
            var candidate = Path.Combine(directory.FullName,
                "src", "ControlPlane.Host", "bin", "Debug", "net10.0", exeName);
            if (File.Exists(candidate))
            {
                return candidate;
            }
        }

        throw new InvalidOperationException(
            "ControlPlane.Host executable not found — build the solution first.");
    }

    private static async Task WaitForReadyAsync(Process process)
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
                    $"Host exited before becoming ready (exit {process.ExitCode}): {stderr}");
            }

            try
            {
                var response = await http.GetAsync(
                    $"http://127.0.0.1:{process.StartInfo.ArgumentList[^1]}/api/health");
                if (response.IsSuccessStatusCode)
                {
                    return;
                }
            }
            catch (HttpRequestException)
            {
                // Not listening yet — keep polling.
            }

            await Task.Delay(200);
        }

        throw new TimeoutException("Host did not become ready within 30s.");
    }

    public async Task TearDownAsync()
    {
        if (Process is { HasExited: false })
        {
            Process.Kill(entireProcessTree: true);
            Process.WaitForExit(5000);
        }

        Process?.Dispose();
        if (Python is not null)
        {
            await Python.TearDownAsync();
            Python = null;
        }

        StubSpawnPath = string.Empty;
        StubLaunchCommand = string.Empty;
        if (DataDir.Length > 0 && Directory.Exists(DataDir))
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

