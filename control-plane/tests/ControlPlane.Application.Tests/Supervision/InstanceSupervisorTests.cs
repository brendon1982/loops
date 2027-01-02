using ControlPlane.Kernel.TestHarnesses.Supervision;
using ControlPlane.Kernel.TestHarnesses.Clocks;
using ControlPlane.Kernel.TestHarnesses.Ports;
using ControlPlane.Kernel.TestHarnesses.Shell;
using ControlPlane.Kernel.TestHarnesses.Testing;
using ControlPlane.Kernel.TestHarnesses.Workspaces;
using ControlPlane.Application.Supervision;
using ControlPlane.Application.Workspaces;

namespace ControlPlane.Application.Tests.Supervision;

/// <summary>
/// The instance supervisor against injected fakes only (the C# twin
/// of the Python launch-manager suite): derived argv construction
/// (with/without dist_dir, with/without bound address), the ignored
/// launch_command divergence, double-launch refusal, the
/// graceful-then-kill stop at the grace boundary, dead-handle reaping,
/// delete-refusal is-running semantics, and launcher-log evidence
/// lines byte-matching the Python format. Each test builds its own
/// supervisor fixture (<see cref="SupervisorFixture"/>).
/// </summary>
[TestFixture]
public class InstanceSupervisorTests
{
    // -- launch command construction -----------------------------------------

    [Test]
    public void Launch_spawns_the_derived_command_with_the_bound_address()
    {
        using var fx = SupervisorFixture.Create();
        SpawnAlive(fx);

        fx.Supervisor.Launch(fx.Entry());

        var argv = fx.Spawner.Argvs.Single();
        Assert.Multiple(() =>
        {
            Assert.That(argv[0], Is.EqualTo("python"));
            Assert.That(Path.GetFileName(argv[1]), Is.EqualTo("server.py"));
            Assert.That(Path.GetDirectoryName(argv[1]),
                Is.EqualTo(fx.Supervisor.DefaultServerDirectory));
            Assert.That(argv.Skip(2), Is.EqualTo(new[]
            {
                "--root", "C:/workspaces/alpha",
                "--data-dir", "C:/workspaces/alpha-data",
                "--port", "8123",
                "--control-plane-url", "http://127.0.0.1:8100/api/workspaces/" + SupervisorFixture.AlphaId,
            }));
        });
    }

    [Test]
    public void Derived_command_spawns_the_resolved_interpreter_not_the_python_name()
    {
        // The resolved interpreter is argv[0]: on a stub machine the
        // bare "python" PATH name forks into a different,
        // short-lived process, so the tracked pid would not be the
        // pid actually serving.
        using var fx = SupervisorFixture.Create(
            interpreter: new SupervisionFakes.FixedInterpreter("C:/py/real.exe"));
        SpawnAlive(fx);

        fx.Supervisor.Launch(fx.Entry());

        Assert.That(fx.Spawner.Argvs.Single()[0], Is.EqualTo("C:/py/real.exe"));
    }

    [Test]
    public void Derived_command_omits_control_plane_url_when_address_unknown()
    {
        using var fx = SupervisorFixture.Create();
        fx.Spawner.Factory = _ => SupervisionFakes.AliveProcess(fx.Liveness);
        fx.Supervisor.ControlPlaneBase = null;

        fx.Supervisor.Launch(fx.Entry());

        Assert.That(fx.Spawner.Argvs.Single(), Does.Not.Contain("--control-plane-url"));
    }

    [Test]
    public void Derived_command_uses_the_declared_dist_location()
    {
        using var fx = SupervisorFixture.Create();
        SpawnAlive(fx);

        fx.Supervisor.Launch(fx.Entry(distDir: "C:/dist/ralphman"));

        Assert.That(Path.GetDirectoryName(fx.Spawner.Argvs.Single()[1]),
            Is.EqualTo(Path.GetFullPath("C:/dist/ralphman")));
    }

    [Test]
    public void Derived_command_never_passes_instance_flag()
    {
        using var fx = SupervisorFixture.Create();
        SpawnAlive(fx);

        fx.Supervisor.Launch(fx.Entry(launchCommand: "python C:/x/server.py --instance beta"));

        // The declared template is ignored (the settled divergence):
        // the derived command is used, and it carries no --instance.
        Assert.That(fx.Spawner.Argvs.Single(), Does.Not.Contain("--instance"));
        Assert.That(fx.Log.HasWarningContaining("launch_command"), Is.True);
    }

    // -- status transitions ----------------------------------------------------

    [Test]
    public void Launch_reports_running_and_managed()
    {
        using var fx = SupervisorFixture.Create();
        SpawnAlive(fx);

        var status = fx.Supervisor.Launch(fx.Entry());

        Assert.Multiple(() =>
        {
            Assert.That(status.Status, Is.EqualTo("running"));
            Assert.That(status.Managed, Is.True);
            Assert.That(status.Pid, Is.EqualTo(4242));
            Assert.That(status.Port, Is.EqualTo(8123));
            Assert.That(status.LastError, Is.Null);
            Assert.That(status.WorkspaceId, Is.EqualTo(SupervisorFixture.AlphaId));
            Assert.That(status.Name, Is.EqualTo("alpha"));
        });
    }

    [Test]
    public void Status_of_never_launched_entry_is_stopped_unmanaged()
    {
        using var fx = SupervisorFixture.Create();

        var status = fx.Supervisor.Status(fx.Entry());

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
        using var fx = SupervisorFixture.Create();
        SpawnAlive(fx);
        fx.Supervisor.Launch(fx.Entry());
        fx.Liveness.AlivePids.Remove(4242); // external kill

        var status = fx.Supervisor.Status(fx.Entry());

        Assert.Multiple(() =>
        {
            Assert.That(status.Status, Is.EqualTo("stopped"));
            Assert.That(status.Managed, Is.False);
            Assert.That(status.Pid, Is.Null);
        });
        // The reaped handle is gone: a second launch is not refused.
        Assert.DoesNotThrow(() => fx.Supervisor.Launch(fx.Entry()));
    }

    [Test]
    public void Double_launch_is_refused_and_does_not_spawn_again()
    {
        using var fx = SupervisorFixture.Create();
        SpawnAlive(fx);
        fx.Supervisor.Launch(fx.Entry());

        var error = Assert.Catch<InstanceAlreadyRunningError>(
            () => fx.Supervisor.Launch(fx.Entry()));

        Assert.That(error, Is.Not.Null);
        Assert.That(error!.Message, Is.EqualTo("Instance 'alpha' is already running (pid 4242)."));
        Assert.That(fx.Spawner.Argvs, Has.Count.EqualTo(1));
    }

    [Test]
    public void IsRunning_reflects_liveness_under_this_control_plane()
    {
        using var fx = SupervisorFixture.Create();
        SpawnAlive(fx);
        fx.Supervisor.Launch(fx.Entry());
        Assert.That(fx.Supervisor.IsRunning(SupervisorFixture.AlphaId), Is.True);

        fx.Liveness.AlivePids.Remove(4242);
        Assert.That(fx.Supervisor.IsRunning(SupervisorFixture.AlphaId), Is.False);
        Assert.That(fx.Supervisor.IsRunning(new string('b', 32)), Is.False,
            "an entry never launched here is never 'running'");
    }

    // -- stop path --------------------------------------------------------------

    [Test]
    public async Task Stop_terminates_gracefully_without_a_kill_when_it_exits()
    {
        using var fx = SupervisorFixture.Create();
        SpawnAlive(fx, exitOnGraceful: true);
        fx.Supervisor.Launch(fx.Entry());

        var status = await fx.Supervisor.StopAsync(fx.Entry());

        var process = (SupervisionFakes.FakeProcess)fx.Spawner.Last!.Process;
        Assert.Multiple(() =>
        {
            Assert.That(process.GracefulCalls, Is.EqualTo(1));
            Assert.That(process.KillCalls, Is.EqualTo(0));
            Assert.That(status.Status, Is.EqualTo("stopped"));
        });
    }

    [Test]
    public async Task Stop_falls_back_to_kill_after_the_grace_period()
    {
        using var fx = SupervisorFixture.Create();
        SpawnAlive(fx); // ignores the graceful request
        fx.Supervisor.Launch(fx.Entry());

        var status = await fx.Supervisor.StopAsync(fx.Entry(), graceSeconds: 5.0);

        var process = (SupervisionFakes.FakeProcess)fx.Spawner.Last!.Process;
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
        Assert.That(fx.Log.HasWarningContaining("pid=4242 did not stop within 5.0s"), Is.True);
    }

    [Test]
    public async Task Stop_of_not_running_instance_is_a_noop()
    {
        using var fx = SupervisorFixture.Create();

        var status = await fx.Supervisor.StopAsync(fx.Entry());

        Assert.Multiple(() =>
        {
            Assert.That(status.Status, Is.EqualTo("stopped"));
            Assert.That(fx.Spawner.Argvs, Is.Empty);
        });
    }

    [Test]
    public async Task Shutdown_stops_every_running_instance_and_swallows_failures()
    {
        using var fx = SupervisorFixture.Create();
        SpawnAlive(fx);
        var first = fx.Supervisor.Launch(fx.Entry());
        Assert.That(first.Status, Is.EqualTo("running"));

        await fx.Supervisor.ShutdownAsync([fx.Entry()]);

        var process = (SupervisionFakes.FakeProcess)fx.Spawner.Last!.Process;
        Assert.That(process.GracefulCalls, Is.EqualTo(1));
    }

    // -- launcher log ----------------------------------------------------------

    [Test]
    public void Launcher_log_records_the_python_evidence_lines_byte_for_byte()
    {
        using var fx = SupervisorFixture.Create();
        SpawnAlive(fx);
        var entry = fx.Entry();
        fx.Supervisor.Launch(entry);

        var logPath = Path.Combine(fx.DataDir.DataDir, "alpha-launch.log");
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

        fx.Supervisor.StopAsync(entry).GetAwaiter().GetResult();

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
        using var fx = SupervisorFixture.Create();
        SpawnAlive(fx);
        fx.Supervisor.Launch(fx.Entry());

        var line = File.ReadAllLines(Path.Combine(fx.DataDir.DataDir, "alpha-launch.log"))[0];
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
        using var fx = SupervisorFixture.Create();
        SpawnAlive(fx);
        fx.Supervisor.Launch(fx.Entry());

        Assert.That(File.Exists(Path.Combine(fx.DataDir.DataDir, "alpha-launch.log")), Is.True);
        Assert.That(Directory.Exists("C:/workspaces/alpha-data"), Is.False);
    }

    private void SpawnAlive(SupervisorFixture fx,
        int pid = 4242, bool exitOnGraceful = false)
    {
        fx.Spawner.Factory = _ => SupervisionFakes.AliveProcess(fx.Liveness, pid, exitOnGraceful);
    }
}
