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

    /// <summary>
    /// The listening stand-in for the workspace server
    /// (StubListener.py, copied into the parity data dir per boot) —
    /// see ControlPlaneHostFixture.ListenerPath.
    /// </summary>
    public string ListenerPath { get; private set; } = string.Empty;

    /// <summary>
    /// The interpreter the stub listener is spawned with (the real
    /// interpreter — see ControlPlaneHostFixture.SystemPython).
    /// </summary>
    public string ListenerInterpreter { get; private set; } = string.Empty;

    /// <summary>
    /// The listening-spawn seam: set by <see cref="ArmListenerSpawn"/>
    /// when a real interpreter was found, empty otherwise (a
    /// parity-test-only skip applies then).
    /// </summary>
    public string? ListenerSpawn { get; private set; }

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

        // The pid-parity stand-in is armed per test case by
        // ArmListenerSpawn (a real interpreter must exist); the parity
        // test's entry port is passed through the launch_command
        // template so the listening stub binds exactly that port —
        // the plane-reported pid can then be compared against the OS
        // listener for it.

        var port = FreePort();
        // The plane itself boots on the REAL interpreter (never the
        // bare ``python`` PATH name — on a stub machine that is a
        // forking launcher stub), the same resolution the parity
        // proof uses for the listening stand-in. With no real
        // interpreter available the bare name stays the last resort
        // (the parity test skips on that machine anyway).
        var interpreter = ControlPlaneHostFixture.SystemPython();
        if (interpreter.Length == 0
            || ControlPlaneHostFixture.IsLauncherStub(interpreter))
        {
            interpreter = "python";
        }

        // The plane's spawn path must also serve the parity
        // launch_command template, which carries the SAME resolved
        // interpreter as an ABSOLUTE path: spawning an absolute
        // ``C:\...\python.exe`` works only when it is a real file, so
        // an unresolved PATH alias named ``python`` (the WindowsApps /
        // Python Manager shim) falls back to the bare name here too —
        // the template and the plane must agree, and the parity
        // test's ignore guard skips on such a machine.
        if (Path.IsPathRooted(interpreter) && !File.Exists(interpreter))
        {
            interpreter = "python";
        }

        Process = new Process
        {
            StartInfo = new ProcessStartInfo(interpreter)
            {
                UseShellExecute = false,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
                RedirectStandardInput = true,
                WorkingDirectory = RepoRoot(),
            },
        };
        // The src layout needs src/ on PYTHONPATH — but ONLY when the
        // booting interpreter is not the repo's own: a venv interpreter
        // (the typical resolution) already resolves ralphman through its
        // site-packages, and a stale repo PYTHONPATH entry would SHADOW
        // that install — mixing this checkout's source with the venv's
        // compiled/installed state and crashing the boot. The venv case
        // is the common one (the operator's real plane runs that way);
        // a bare system interpreter gets the repo path so the checkout
        // still boots.
        if (!interpreter.StartsWith(
                Path.Combine("venv", "Scripts"),
                StringComparison.OrdinalIgnoreCase)
            && !interpreter.Contains(".venv", StringComparison.OrdinalIgnoreCase)
            && !interpreter.Contains("venv", StringComparison.OrdinalIgnoreCase))
        {
            Process.StartInfo.Environment["PYTHONPATH"] =
                Path.Combine(RepoRoot(), "src");
        }
        Process.StartInfo.ArgumentList.Add("-m");
        Process.StartInfo.ArgumentList.Add("ralphman.control_plane");
        Process.StartInfo.ArgumentList.Add("--host");
        Process.StartInfo.ArgumentList.Add("127.0.0.1");
        Process.StartInfo.ArgumentList.Add("--port");
        Process.StartInfo.ArgumentList.Add(port.ToString());
        Process.StartInfo.ArgumentList.Add("--data-dir");
        Process.StartInfo.ArgumentList.Add(DataDir);
        Process.Start();
        // The plane's own stdin pipe is closed right after start: the
        // plane's Popen leaves stdin=None, so its children inherit
        // the host's stdin — under ``dotnet test`` that handle is
        // already dead, and the spawned stub would exit on any stdin
        // read. A closed (not redirected-empty) pipe gives the stub
        // its unambiguous "stdin is done" signal instead.
        Process.StandardInput.Close();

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

    /// <summary>
    /// Arms the pid-parity listening stand-in for the test case's
    /// reserved port: the launch_command template points at
    /// StubListener.py with <c>--port &lt;reserved&gt;</c> (the Python
    /// plane honors the template wholly), spawned with the REAL
    /// interpreter — never a launcher stub on PATH — so the tracked
    /// pid is the listening pid on stub machines too.
    /// </summary>
    public void ArmListenerSpawn(int port)
    {
        ListenerPath = Path.Combine(DataDir, "StubListener.py");
        File.Copy(ListenerSourcePath(), ListenerPath);
        ListenerInterpreter = ControlPlaneHostFixture.SystemPython();
        if (ListenerInterpreter.Length == 0)
        {
            return;
        }

        var script = QuotedForShlex(ListenerPath);
        var interpreterArg = QuotedForShlex(ListenerInterpreter);
        // The WindowsApps/Python Manager launcher stubs fork into a
        // different process — spawning through one would break the
        // very pid-parity this stand-in proves (the tracked pid
        // would be a stub that exits at hand-off). Without a real
        // interpreter the parity test skips.
        if (ControlPlaneHostFixture.IsLauncherStub(ListenerInterpreter))
        {
            return;
        }

        StubLaunchCommand = $"{interpreterArg} {script} --port {port}";
        ListenerSpawn = ListenerPath;
    }

    /// <summary>
    /// Quotes a path for the Python plane's POSIX-shlex template split:
    /// backslashes become forward slashes (POSIX shlex treats a
    /// backslash as an escape character and would eat them), and
    /// spaces are escaped (``\ ``). The validation quote-ban forbids
    /// surrounding quotes in a launch_command, so backslash-escaping
    /// spaces is the only way to carry a spaced path (the temp dir can
    /// contain spaces — ``C:\Users\<user>\...\Temp``). shlex.split
    /// restores both forms to the original path.
    /// </summary>
    private static string QuotedForShlex(string path)
    {
        return path.Replace('\\', '/').Replace(" ", "\\ ");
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

    private static string ListenerSourcePath()
    {
        for (var directory = new DirectoryInfo(AppContext.BaseDirectory);
             directory is not null;
             directory = directory.Parent)
        {
            var candidate = Path.Combine(directory.FullName, "StubListener.py");
            if (File.Exists(candidate))
            {
                return candidate;
            }
        }

        throw new InvalidOperationException("StubListener.py not found above the test binary.");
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
        ListenerPath = string.Empty;
        ListenerInterpreter = string.Empty;
        ListenerSpawn = null;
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


