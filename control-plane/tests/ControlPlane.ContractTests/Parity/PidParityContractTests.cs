using System.Diagnostics;
using System.Net;
using System.Net.NetworkInformation;
using System.Net.Sockets;
using System.Text.Json;

namespace ControlPlane.ContractTests.Parity;

/// <summary>
/// The pid-parity contract: after starting an instance through the
/// plane, the pid the plane reports is the pid actually serving — the
/// OS listener on the entry's port and the plane's status agree. This
/// is the regression the launcher-stub bug broke: a plane that spawned
/// the bare <c>python</c> PATH name tracked a short-lived stub pid
/// while the real server ran under a pid the plane never saw, so the
/// plane reported a running instance as "stopped".
///
/// The instance is the listening stand-in (StubListener.py — a real
/// interpreter binding the entry's port), never the real workspace
/// server; both targets spawn it through their test-only stub seams
/// (CONTROL_PLANE_STUB_LISTENER on the C# host, the launch_command
/// template on the Python plane) with the REAL interpreter, so the
/// proof runs on stub machines too. The suite is dual-target by
/// construction: it runs against either plane (CP_BASE_URL selection
/// in ControlPlaneHostFixture).
/// </summary>
[TestFixture]
public class PidParityContractTests
{
    [Test]
    public async Task The_plane_tracked_pid_is_the_pid_serving_the_entry_port()
    {
        var (id, port) = await CreateEntryAsync();

        var start = await Client.Post($"/api/workspaces/{id}/start", "{}");
        Assert.That(start.Status, Is.EqualTo(HttpStatusCode.OK));
        var status = start.Json.RootElement.GetProperty("status").GetString();
        var reportedPid = start.Json.RootElement.GetProperty("pid");
        Assert.Multiple(() =>
        {
            Assert.That(status, Is.EqualTo("running"),
                "the plane must report the instance as running — a tracked "
                + "stub pid (the launcher-stub bug) reaps it as stopped");
            Assert.That(reportedPid.ValueKind, Is.EqualTo(JsonValueKind.Number));
        });

        // The OS listener on the entry's port IS the tracked pid: the
        // spawn produced a single process (the resolved real
        // interpreter), not a fork hand-off to an untracked child.
        var listeningPid = await WaitForListenerPidAsync(port);

        Assert.That(listeningPid, Is.EqualTo(reportedPid.GetInt32()),
            $"the pid serving port {port} must be the pid the plane tracks");
    }

    private ControlPlaneHostFixture Host { get; } = new();

    // Lazy: BaseUrl is only resolved after SetUpAsync boots the host.
    private ControlPlaneClient Client { get; set; } = null!;

    [SetUp]
    public async Task StartHost()
    {
        // The entry's port is reserved up front so both targets can
        // aim the listening stand-in at it: the C# host through the
        // port-scoped listener seam, the Python plane through the
        // launch_command template (armed post-boot).
        Host.ReserveListenerPort();
        await Host.SetUpAsync();

        if (Host.ListenerInterpreter.Length == 0)
        {
            Assert.Ignore(
                "No real Python interpreter available to spawn the "
                + "listening stand-in (set RALPHMAN_PYTHON); the "
                + "pid-parity proof would go through a launcher "
                + "stub on PATH.");
        }

        Client = new ControlPlaneClient(Host.BaseUrl);
    }

    [TearDown]
    public Task StopHost() => Host.TearDownAsync();

    private async Task<(string Id, int Port)> CreateEntryAsync(string name = "parity")
    {
        var port = Host.ListenerPort!.Value;
        var dataDir = Path.Combine(Host.DataDir, "data-" + name);
        var response = await Client.Post("/api/workspaces",
            "{\"name\": \"" + name + "\", \"workspace_directory\": \"C:/wd/" + name
            + "\", \"data_dir\": " + JsonSerializer.Serialize(dataDir)
            + ", \"port\": " + port
            // The Python target carries the listening stand-in as the
            // entry's launch_command (armed by the fixture); the C#
            // target spawns it through its own scoped seam instead.
            + (Host.StubLaunchCommand.Length > 0
                ? ", \"launch_command\": "
                  + JsonSerializer.Serialize(Host.StubLaunchCommand)
                : string.Empty)
            + "}");

        Assert.That(response.Status, Is.EqualTo(HttpStatusCode.Created));
        var id = response.Json.RootElement.GetProperty("id").GetString()!;
        return (id, port);
    }


    /// <summary>
    /// Polls until the entry's port has an OS listener and returns the
    /// owning pid (the plane's spawn is detached — the stub may need a
    /// moment to bind).
    /// </summary>
    private static async Task<int> WaitForListenerPidAsync(int port)
    {
        var deadline = DateTime.UtcNow.AddSeconds(20);
        while (DateTime.UtcNow < deadline)
        {
            var owner = ListenerOwnerPid(port);
            if (owner is not null)
            {
                return owner.Value;
            }

            await Task.Delay(200);
        }

        throw new TimeoutException(
            $"No process listened on port {port} within 20s of the start.");
    }

    /// <summary>
    /// The pid owning the listener on <paramref name="port"/>, or null
    /// when nothing listens yet. <c>GetActiveTcpListeners</c> carries
    /// no pid, so the owner comes from the OS listener table through
    /// the netstat evidence (<c>netstat -ano -p TCP</c> on Windows,
    /// <c>lsof</c> on POSIX) — the same evidence an operator would
    /// read to answer "who serves this port".
    /// </summary>
    private static int? ListenerOwnerPid(int port)
    {
        if (!IPGlobalProperties.GetIPGlobalProperties()
                .GetActiveTcpListeners()
                .Any(endpoint => endpoint.Port == port))
        {
            return null;
        }

        return OperatingSystem.IsWindows()
            ? WindowsListenerPid(port)
            : PosixListenerPid(port);
    }

    private static int? WindowsListenerPid(int port)
    {
        // The LISTENING rows of "netstat -ano -p TCP": the last
        // column is the owning pid.
        var (exitCode, output) = Run("netstat", "-ano -p TCP");
        if (exitCode != 0)
        {
            return null;
        }

        foreach (var line in output.Split('\n'))
        {
            var columns = line.Split(' ', StringSplitOptions.RemoveEmptyEntries);
            if (columns.Length >= 5 && columns[0].Trim() == "TCP"
                && columns[1].EndsWith($":{port}")
                && columns[3] == "LISTENING"
                && int.TryParse(columns[4], out var pid))
            {
                return pid;
            }
        }

        return null;
    }

    private static int? PosixListenerPid(int port)
    {
        var (exitCode, output) = Run("lsof", $"-t -iTCP:{port} -sTCP:LISTEN");
        if (exitCode != 0)
        {
            return null;
        }

        return int.TryParse(output.Trim(), out var pid) ? pid : null;
    }

    private static (int ExitCode, string Output) Run(string program, string arguments)
    {
        using var process = new Process
        {
            StartInfo = new ProcessStartInfo(program)
            {
                UseShellExecute = false,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
            },
        };
        foreach (var argument in arguments.Split(' '))
        {
            process.StartInfo.ArgumentList.Add(argument);
        }

        process.Start();
        var output = process.StandardOutput.ReadToEnd();
        process.WaitForExit(5000);
        return (process.ExitCode, output);
    }

}
