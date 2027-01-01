using System.Diagnostics;
using System.Net.NetworkInformation;
using System.Net.Sockets;
using System.Text;

namespace ControlPlane.ContractTests;

/// <summary>
/// Boots the built ControlPlane.Host executable against a temp data
/// dir for one test. The suite can be re-pointed at the Python plane
/// later via the CP_BASE_URL environment variable (parity runs the
/// same assertions against the other implementation); when it is set,
/// the local host is not started and <see cref="BaseUrl"/> returns the
/// override instead.
/// </summary>
public sealed class ControlPlaneHostFixture
{
    private Process? Process { get; set; }

    public string BaseUrl { get; private set; } = string.Empty;

    public string DataDir { get; private set; } = string.Empty;

    /// <summary>
    /// The supervision stub the host was booted with (path to the
    /// .cmd stand-in, passed via CONTROL_PLANE_STUB_SPAWN). Empty when
    /// the suite is re-pointed at a remote plane (CP_BASE_URL).
    /// </summary>
    public string StubSpawnPath { get; private set; } = string.Empty;

    public async Task SetUpAsync()
    {
        var overrideUrl = Environment.GetEnvironmentVariable("CP_BASE_URL");
        if (!string.IsNullOrEmpty(overrideUrl))
        {
            BaseUrl = overrideUrl.TrimEnd('/');
            DataDir = string.Empty; // the remote plane owns its own data dir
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

    public Task TearDownAsync()
    {
        if (Process is { HasExited: false })
        {
            Process.Kill(entireProcessTree: true);
            Process.WaitForExit(5000);
        }

        Process?.Dispose();
        StubSpawnPath = string.Empty;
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

        return Task.CompletedTask;
    }
}

