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

    /// <summary>
    /// The listening stand-in for the workspace server
    /// (StubListener.py, copied into the fixture's data dir per boot):
    /// it actually binds a port, so the pid-parity contract test can
    /// compare the plane-reported pid against the OS listener. The
    /// spawned interpreter is the real one — spawning the resolved
    /// interpreter is the property under test, so the stub must never
    /// go through a launcher stub on PATH.
    /// </summary>
    public string ListenerPath { get; private set; } = string.Empty;

    /// <summary>
    /// The interpreter the stub listener is spawned with (resolved so
    /// a stub-machine PATH ``python`` never enters the parity proof;
    /// see <see cref="SystemPython"/>).
    /// </summary>
    public string ListenerInterpreter { get; private set; } = string.Empty;

    /// <summary>
    /// The armed listening stand-in's path (empty when no real
    /// interpreter was found — a parity-test-only skip applies then).
    /// </summary>
    public string ListenerSpawn { get; private set; } = string.Empty;

    /// <summary>
    /// The port the parity test case reserved for its entry: when set,
    /// the host boots with the listening-spawn seam scoped to this
    /// port alone (other supervision tests keep the StubServer.cmd
    /// seam for their ports).
    /// </summary>
    public int? ListenerPort { get; private set; }

    /// <summary>
    /// Reserves the parity entry's port BEFORE the host boots
    /// (optional — only the pid-parity test calls it, then
    /// <see cref="SetUpAsync"/>). Other suites boot directly.
    /// </summary>
    public void ReserveListenerPort()
    {
        ListenerPort = FreePort();
    }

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
            // Arm the listening stand-in BEFORE reading the properties
            // below: arming rewrites StubLaunchCommand to the armed
            // interpreter+port template, and copying it first would
            // capture the unarmed StubServer.cmd template instead.
            if (ListenerPort is { } reservedPort)
            {
                Python.ArmListenerSpawn(reservedPort);
            }

            StubSpawnPath = Python.StubSpawnPath;
            StubLaunchCommand = Python.StubLaunchCommand;
            // The armed stand-in's interpreter (empty when none was
            // found — the parity test's ignore guard reads it).
            ListenerInterpreter = Python.ListenerInterpreter;
            ListenerSpawn = Python.ListenerSpawn ?? string.Empty;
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

        // The host always boots on its OWN free port: the parity
        // test's reserved port belongs to the entry (and its
        // listening stand-in) alone — booting the host there would
        // bind the entry's port itself and make the pid-parity
        // netstat lookup find the host's pid instead.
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
        // The pid-parity seam, scoped per test case: the fixture host
        // is shared across the suite, so the listener replacement
        // applies to the parity test's reserved port alone — an
        // unscoped seam would hijack every other supervision test's
        // spawn.
        if (ListenerPort is { } parityPort)
        {
            PrepareListener();
            if (ListenerInterpreter.Length > 0)
            {
                Process.StartInfo.Environment["CONTROL_PLANE_STUB_LISTENER"] = ListenerPath;
                Process.StartInfo.Environment["CONTROL_PLANE_STUB_LISTENER_PYTHON"] =
                    ListenerInterpreter;
                Process.StartInfo.Environment["CONTROL_PLANE_STUB_LISTENER_PORTS"] =
                    parityPort.ToString();
            }
            // No real interpreter: the host boots without the listener
            // seam and the parity test's ignore guard skips the case.
        }

        Process.Start();

        BaseUrl = $"http://127.0.0.1:{port}";
        await WaitForReadyAsync(Process);
    }

    /// <summary>
    /// Copies the listening stand-in into the data dir and records the
    /// real interpreter it will be spawned with (see
    /// <see cref="ListenerPath"/>).
    /// </summary>
    private void PrepareListener()
    {
        ListenerPath = Path.Combine(DataDir, "StubListener.py");
        File.Copy(ListenerSourcePath(), ListenerPath);
        ListenerInterpreter = SystemPython();
        ListenerSpawn = ListenerInterpreter.Length > 0 ? ListenerPath : string.Empty;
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

    /// <summary>
    /// The listening stand-in shipped with this test project.
    /// </summary>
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

    /// <summary>
    /// The real Python interpreter for spawning stub listeners:
    /// RALPHMAN_PYTHON when set (the operator's explicit choice),
    /// else this process's own executable when it is a real
    /// interpreter (the C# target's dotnet test process is dotnet
    /// itself, never Python), else <c>python</c> resolved through the
    /// PATH layers — with the Microsoft Store / Python Manager
    /// launcher stubs rejected (they fork into a different process,
    /// breaking the very pid-parity the stub listener proves) but the
    /// Python Manager's <c>py</c> alias launcher accepted (a single
    /// process, unlike the store stub), and finally the Python
    /// Manager's <c>pythoncore-*</c> install directories probed
    /// directly (a PATH layer may carry only stub aliases while the
    /// real interpreter sits in the Manager's install tree). Empty
    /// when nothing real is found — the parity test skips then.
    /// </summary>
    internal static string SystemPython()
    {
        var configured = (Environment.GetEnvironmentVariable("RALPHMAN_PYTHON")
            ?? string.Empty).Trim();
        if (configured.Length > 0 && File.Exists(configured))
        {
            return configured;
        }

        if (Environment.ProcessPath is { } self
            && !IsLauncherStub(self)
            && Path.GetFileName(self)
                .StartsWith("python", StringComparison.OrdinalIgnoreCase))
        {
            return self;
        }

        return ResolvePathPython() ?? ResolveManagerInstallPython() ?? string.Empty;
    }

    /// <summary>
    /// True for the Microsoft Store / Python Manager shims (they
    /// spawn a different process than the one returned by the launch:
    /// the exact fork hand-off the pid-parity contract forbids).
    /// Two shapes: the well-known stub directories (WindowsApps,
    /// PythonManager, Python Software Foundation) hold shims named
    /// ``python.exe``/``python3.exe``/``py.exe``; the Manager's
    /// alias directory (``%LocalAppData%\Python\bin``) holds hard
    /// links that hand off to the Manager regardless of name, so
    /// EVERY interpreter-named file there is a stub. A hard link is
    /// only benign when its target is itself — the Manager's
    /// ``pythoncore-*`` installs — which the install-tree probe
    /// resolves to directly rather than through the alias directory.
    /// </summary>
    internal static bool IsLauncherStub(string path)
    {
        if (path.Contains(Path.Combine("Microsoft", "WindowsApps"),
                StringComparison.OrdinalIgnoreCase)
            || path.Contains("PythonManager", StringComparison.OrdinalIgnoreCase)
            || path.Contains("Python Software Foundation",
                StringComparison.OrdinalIgnoreCase))
        {
            return true;
        }

        var name = Path.GetFileName(path);
        if (!name.StartsWith("python", StringComparison.OrdinalIgnoreCase)
            && !name.Equals("py.exe", StringComparison.OrdinalIgnoreCase))
        {
            return false;
        }

        return IsManagerAliasDirectory(Path.GetDirectoryName(path)
            ?? string.Empty);
    }

    /// <summary>
    /// Whether <paramref name="directory"/> is the Python Manager's
    /// alias directory (``%LocalAppData%\Python\bin``), whose every
    /// entry hands off to the Manager process instead of running
    /// in-place.
    /// </summary>
    private static bool IsManagerAliasDirectory(string directory)
    {
        if (directory.Length == 0)
        {
            return false;
        }

        var local = Environment.GetFolderPath(
            Environment.SpecialFolder.LocalApplicationData);
        if (local.Length == 0)
        {
            return false;
        }

        var aliasDir = Path.Combine(local, "Python", "bin");
        return string.Equals(
            Path.GetFullPath(directory), Path.GetFullPath(aliasDir),
            StringComparison.OrdinalIgnoreCase);
    }

    private static string? ResolvePathPython()
    {
        // The user/machine PATH layers, not the process PATH: the
        // git-bash-launched test host runs with the shell's PATH only,
        // which may carry the store stubs and none of the real
        // installs. Each layer is scanned in order; the first
        // non-stub ``python.exe`` wins. A layer whose only candidates
        // are stubs does NOT stop the search: the next layer may hold
        // a real install, and when no layer resolves the caller probes
        // the Manager's install tree.
        foreach (var scope in new[]
                 {
                     EnvironmentVariableTarget.Process,
                     EnvironmentVariableTarget.User,
                     EnvironmentVariableTarget.Machine,
                 })
        {
            var pathVar = scope == EnvironmentVariableTarget.Process
                ? Environment.GetEnvironmentVariable("PATH")
                : Environment.GetEnvironmentVariable("PATH", scope);
            if (string.IsNullOrEmpty(pathVar))
            {
                continue;
            }

            foreach (var dir in pathVar.Split(Path.PathSeparator,
                         StringSplitOptions.RemoveEmptyEntries))
            {
                var exe = Path.Combine(dir.Trim(), "python.exe");
                if (!File.Exists(exe))
                {
                    continue;
                }

                if (!IsLauncherStub(exe))
                {
                    return exe;
                }

                // Stub candidates only — nothing else to try per
                // directory: a REAL install is its own directory and
                // was already accepted by the check above.
            }
        }

        return null;
    }

    /// <summary>
    /// The Python Manager's install tree: ``%LocalAppData%\Python``
    /// carries ``pythoncore-&lt;ver&gt;-64\python.exe`` per installed
    /// version (the real single-process interpreter) next to
    /// ``bin\`` — a directory of alias shims that fork into the
    /// Manager, which <see cref="IsLauncherStub"/> rejects. The probe
    /// is the last resort for machines whose PATH layers hold only
    /// stub aliases.
    /// </summary>
    private static string? ResolveManagerInstallPython()
    {
        var root = Environment.GetFolderPath(
            Environment.SpecialFolder.LocalApplicationData);
        if (root.Length == 0)
        {
            return null;
        }

        var pythonDir = Path.Combine(root, "Python");
        if (!Directory.Exists(pythonDir))
        {
            return null;
        }

        foreach (var dir in Directory.GetDirectories(pythonDir)
                     .Where(directory =>
                         new DirectoryInfo(directory).Name.StartsWith(
                             "pythoncore-", StringComparison.OrdinalIgnoreCase))
                     .OrderByDescending(directory => directory,
                         StringComparer.Ordinal))
        {
            var exe = Path.Combine(dir, "python.exe");
            if (File.Exists(exe) && !IsLauncherStub(exe))
            {
                return exe;
            }
        }

        return null;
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
        ListenerPath = string.Empty;
        ListenerInterpreter = string.Empty;
        ListenerSpawn = string.Empty;
        ListenerPort = null;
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

