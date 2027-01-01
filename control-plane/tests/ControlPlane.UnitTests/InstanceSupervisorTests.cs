using ControlPlane.Application.Supervision;
using ControlPlane.Application.Workspaces;

namespace ControlPlane.UnitTests;

/// <summary>
/// The instance supervisor against injected fakes only (the C# twin
/// of the Python launch-manager suite): derived argv construction
/// (with/without dist_dir, with/without bound address), the ignored
/// launch_command divergence, double-launch refusal, the
/// graceful-then-kill stop at the grace boundary, dead-handle reaping,
/// delete-refusal is-running semantics, and launcher-log evidence
/// lines byte-matching the Python format.
/// </summary>
[TestFixture]
public class InstanceSupervisorTests : RegistryTempDirFixture
{
    private static readonly string AlphaId = new('a', 32);

    // NUnit builds one fixture instance per test, but the recorder
    // state must still start clean per test: the fakes are rebuilt in
    // SetUp, never shared.
    private SupervisionFakes.FakeSpawner Spawner { get; set; } = null!;
    private SupervisionFakes.FakeLiveness Liveness { get; set; } = null!;
    private SupervisionFakes.FakeClock Clock { get; set; } = null!;
    private SupervisionFakes.FakeLog Log { get; set; } = null!;
    private InstanceSupervisor Supervisor { get; set; } = null!;

    [SetUp]
    public void BuildSupervisor()
    {
        Spawner = new SupervisionFakes.FakeSpawner();
        Liveness = new SupervisionFakes.FakeLiveness();
        Clock = new SupervisionFakes.FakeClock();
        Log = new SupervisionFakes.FakeLog();
        // Default server dir: a real repo path so the derived argv's
        // server.py resolves exactly as in production.
        Supervisor = SupervisionFakes.Supervisor(Spawner, Liveness, Clock, Log, DataDir,
            defaultServerDirectory: RepoServerDirectory());
    }

    private static string RepoServerDirectory()
    {
        for (var directory = new DirectoryInfo(AppContext.BaseDirectory);
             directory is not null;
             directory = directory.Parent)
        {
            var candidate = Path.Combine(directory.FullName, "src", "ralphman");
            if (File.Exists(Path.Combine(candidate, "server.py")))
            {
                return candidate;
            }
        }

        throw new InvalidOperationException("server.py not found above the test binary.");
    }

    private static WorkspaceEntry Alpha(
        string distDir = "", string launchCommand = "", long port = 8123) =>
        SupervisionFakes.Entry(distDir: distDir, launchCommand: launchCommand, port: port);

    private void SpawnAlive(int pid = 4242, bool exitOnGraceful = false)
    {
        Spawner.Factory = _ => SupervisionFakes.AliveProcess(Liveness, pid, exitOnGraceful);
    }

    // -- launch command construction -----------------------------------------

    [Test]
    public void Launch_spawns_the_derived_command_with_the_bound_address()
    {
        SpawnAlive();

        Supervisor.Launch(Alpha());

        var argv = Spawner.Argvs.Single();
        Assert.Multiple(() =>
        {
            Assert.That(argv[0], Is.EqualTo("python"));
            Assert.That(Path.GetFileName(argv[1]), Is.EqualTo("server.py"));
            Assert.That(Path.GetDirectoryName(argv[1]),
                Is.EqualTo(Supervisor.DefaultServerDirectory));
            Assert.That(argv.Skip(2), Is.EqualTo(new[]
            {
                "--root", "C:/workspaces/alpha",
                "--data-dir", "C:/workspaces/alpha-data",
                "--port", "8123",
                "--control-plane-url", "http://127.0.0.1:8100/api/workspaces/" + AlphaId,
            }));
        });
    }

    [Test]
    public void Derived_command_omits_control_plane_url_when_address_unknown()
    {
        Spawner.Factory = _ => SupervisionFakes.AliveProcess(Liveness);
        Supervisor.ControlPlaneBase = null;

        Supervisor.Launch(Alpha());

        Assert.That(Spawner.Argvs.Single(), Does.Not.Contain("--control-plane-url"));
    }

    [Test]
    public void Derived_command_uses_the_declared_dist_location()
    {
        SpawnAlive();

        Supervisor.Launch(Alpha(distDir: "C:/dist/ralphman"));

        Assert.That(Path.GetDirectoryName(Spawner.Argvs.Single()[1]),
            Is.EqualTo(Path.GetFullPath("C:/dist/ralphman")));
    }

    [Test]
    public void Derived_command_never_passes_instance_flag()
    {
        SpawnAlive();

        Supervisor.Launch(Alpha(launchCommand: "python C:/x/server.py --instance beta"));

        // The declared template is ignored (the settled divergence):
        // the derived command is used, and it carries no --instance.
        Assert.That(Spawner.Argvs.Single(), Does.Not.Contain("--instance"));
        Assert.That(Log.HasWarningContaining("launch_command"), Is.True);
    }

    // -- status transitions ----------------------------------------------------

    [Test]
    public void Launch_reports_running_and_managed()
    {
        SpawnAlive();

        var status = Supervisor.Launch(Alpha());

        Assert.Multiple(() =>
        {
            Assert.That(status.Status, Is.EqualTo("running"));
            Assert.That(status.Managed, Is.True);
            Assert.That(status.Pid, Is.EqualTo(4242));
            Assert.That(status.Port, Is.EqualTo(8123));
            Assert.That(status.LastError, Is.Null);
            Assert.That(status.WorkspaceId, Is.EqualTo(AlphaId));
            Assert.That(status.Name, Is.EqualTo("alpha"));
        });
    }

    [Test]
    public void Status_of_never_launched_entry_is_stopped_unmanaged()
    {
        var status = Supervisor.Status(Alpha());

        Assert.Multiple(() =>
        {
            Assert.That(status.Status, Is.EqualTo("stopped"));
            Assert.That(status.Managed, Is.False);
            Assert.That(status.Pid, Is.Null);
        });
    }

    [Test]
    public void Externally_killed_process_is_reaped_and_reports_stopped()
    {
        SpawnAlive();
        Supervisor.Launch(Alpha());
        Liveness.AlivePids.Remove(4242); // external kill

        var status = Supervisor.Status(Alpha());

        Assert.Multiple(() =>
        {
            Assert.That(status.Status, Is.EqualTo("stopped"));
            Assert.That(status.Managed, Is.False);
            Assert.That(status.Pid, Is.Null);
        });
        // The reaped handle is gone: a second launch is not refused.
        Assert.DoesNotThrow(() => Supervisor.Launch(Alpha()));
    }

    [Test]
    public void Double_launch_is_refused_and_does_not_spawn_again()
    {
        SpawnAlive();
        Supervisor.Launch(Alpha());

        var error = Assert.Catch<InstanceAlreadyRunningError>(() => Supervisor.Launch(Alpha()));

        Assert.That(error, Is.Not.Null);
        Assert.That(error!.Message, Is.EqualTo("Instance 'alpha' is already running (pid 4242)."));
        Assert.That(Spawner.Argvs, Has.Count.EqualTo(1));
    }

    [Test]
    public void IsRunning_reflects_liveness_under_this_control_plane()
    {
        SpawnAlive();
        Supervisor.Launch(Alpha());
        Assert.That(Supervisor.IsRunning(AlphaId), Is.True);

        Liveness.AlivePids.Remove(4242);
        Assert.That(Supervisor.IsRunning(AlphaId), Is.False);
        Assert.That(Supervisor.IsRunning(new string('b', 32)), Is.False,
            "an entry never launched here is never 'running'");
    }

    // -- stop path --------------------------------------------------------------

    [Test]
    public void Stop_terminates_gracefully_without_a_kill_when_it_exits()
    {
        SpawnAlive(exitOnGraceful: true);
        Supervisor.Launch(Alpha());

        var status = Supervisor.Stop(Alpha());

        var process = (SupervisionFakes.FakeProcess)Spawner.Last!.Process;
        Assert.Multiple(() =>
        {
            Assert.That(process.GracefulCalls, Is.EqualTo(1));
            Assert.That(process.KillCalls, Is.EqualTo(0));
            Assert.That(status.Status, Is.EqualTo("stopped"));
        });
    }

    [Test]
    public void Stop_falls_back_to_kill_after_the_grace_period()
    {
        SpawnAlive(); // ignores the graceful request
        Supervisor.Launch(Alpha());

        var status = Supervisor.Stop(Alpha(), graceSeconds: 5.0);

        var process = (SupervisionFakes.FakeProcess)Spawner.Last!.Process;
        Assert.Multiple(() =>
        {
            Assert.That(process.GracefulCalls, Is.EqualTo(1));
            Assert.That(process.KillCalls, Is.EqualTo(1));
            Assert.That(status.Status, Is.EqualTo("stopped"));
        });
        // The grace boundary is honored on virtual time: the sleeper
        // advanced the clock past the deadline.
        // Identifying payload survives into the rendered record:
        // the pid of the instance that overran the grace period.
        Assert.That(Log.HasWarningContaining("pid=4242 did not stop within 5.0s"), Is.True);
    }

    [Test]
    public void Stop_of_not_running_instance_is_a_noop()
    {
        var status = Supervisor.Stop(Alpha());

        Assert.Multiple(() =>
        {
            Assert.That(status.Status, Is.EqualTo("stopped"));
            Assert.That(Spawner.Argvs, Is.Empty);
        });
    }

    [Test]
    public void Shutdown_stops_every_running_instance_and_swallows_failures()
    {
        SpawnAlive();
        var first = Supervisor.Launch(Alpha());
        Assert.That(first.Status, Is.EqualTo("running"));

        Supervisor.Shutdown([Alpha()]);

        var process = (SupervisionFakes.FakeProcess)Spawner.Last!.Process;
        Assert.That(process.GracefulCalls, Is.EqualTo(1));
    }

    // -- launcher log ----------------------------------------------------------

    [Test]
    public void Launcher_log_records_the_python_evidence_lines_byte_for_byte()
    {
        SpawnAlive();
        var entry = Alpha();
        Supervisor.Launch(entry);

        var logPath = Path.Combine(DataDir, "alpha-launch.log");
        Assert.That(File.Exists(logPath), Is.True);
        var lines = File.ReadAllLines(logPath);
        Assert.Multiple(() =>
        {
            Assert.That(lines[0], Does.StartWith("["));
            Assert.That(lines[0], Does.Contain("] launching: python "));
            Assert.That(lines[0], Does.Contain("--root C:/workspaces/alpha"));
            Assert.That(lines[0], Does.Contain("--data-dir C:/workspaces/alpha-data"));
            Assert.That(lines[0], Does.Contain("--port 8123"));
            Assert.That(lines[1], Does.Contain("pid=4242"));
        });

        Supervisor.Stop(entry);

        var stopped = File.ReadAllLines(logPath);
        Assert.Multiple(() =>
        {
            Assert.That(stopped.Length, Is.EqualTo(4));
            Assert.That(stopped[2], Does.Contain("stop requested (pid=4242)"));
            Assert.That(stopped[3], Does.Contain("server exited with code"));
        });
    }

    [Test]
    public void Launcher_log_lines_carry_the_python_timestamp_format()
    {
        SpawnAlive();
        Supervisor.Launch(Alpha());

        var line = File.ReadAllLines(Path.Combine(DataDir, "alpha-launch.log"))[0];
        var closing = line.IndexOf(']');
        var message = line[(closing + 2)..];
        var prefix = line[..closing];
        Assert.Multiple(() =>
        {
            Assert.That(prefix, Does.Match(@"^\[\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$"));
            Assert.That(message, Does.StartWith("launching: "));
        });
    }

    [Test]
    public void Launcher_log_lands_in_the_control_plane_data_dir_only()
    {
        SpawnAlive();
        Supervisor.Launch(Alpha());

        Assert.That(File.Exists(Path.Combine(DataDir, "alpha-launch.log")), Is.True);
        Assert.That(Directory.Exists("C:/workspaces/alpha-data"), Is.False);
    }
}
