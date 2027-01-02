using ControlPlane.Infrastructure.Locking;
using ControlPlane.Kernel.TestHarnesses.Clocks;
using ControlPlane.Kernel.TestHarnesses.Ports;
using ControlPlane.Kernel.TestHarnesses.Shell;
using ControlPlane.Kernel.TestHarnesses.Supervision;
using ControlPlane.Kernel.TestHarnesses.Testing;
using ControlPlane.Kernel.TestHarnesses.Workspaces;

namespace ControlPlane.Infrastructure.Tests.Locking;

/// <summary>
/// The single-writer data-dir lock: acquire stamps the PID file with
/// the wire shape Python reads (lowercase pid/started); a live holder
/// refuses a second acquire with the Python-shaped message; a lock
/// stamped with a dead PID is taken over; release lets the next
/// acquirer in. Contention is simulated by locking the file from the
/// test process itself (the same OS primitive the host uses). Each
/// test builds its own temp dir fixture.
/// </summary>
[TestFixture]
public class DataDirLockTests
{
    [Test]
    public void Acquire_stamps_the_pid_file_with_the_python_wire_shape()
    {
        using var dir = TempDataDirFixture.Create();
        using var held = new DataDirLock(dir.DataDir).Acquire();

        var stamp = File.ReadAllText(Path.Combine(dir.DataDir, DataDirLock.StampFileName));
        Assert.That(stamp, Does.Contain("\"pid\""));
        Assert.That(stamp, Does.Contain("\"started\""));
        Assert.That(stamp, Does.Not.Contain("\"Pid\""), "Python reads the lowercase keys");
        Assert.That(stamp, Does.Contain(Environment.ProcessId.ToString()));
    }

    [Test]
    public void A_live_holder_refuses_a_second_acquire()
    {
        using var dir = TempDataDirFixture.Create();
        using var held = new DataDirLock(dir.DataDir).Acquire();

        var error = Assert.Catch<DataDirLockedException>(
            () => new DataDirLock(dir.DataDir).Acquire());

        Assert.That(error, Is.Not.Null);
        Assert.That(error!.Message, Does.StartWith($"Data directory is already in use: {Path.Combine(dir.DataDir, DataDirLock.LockFileName)}"));
        Assert.That(error.Message, Does.Contain($"PID {Environment.ProcessId}"));
        Assert.That(error.Message, Does.Contain("still running"));
    }

    [Test]
    public void Release_lets_the_next_acquirer_in()
    {
        using var dir = TempDataDirFixture.Create();
        var first = new DataDirLock(dir.DataDir).Acquire();
        first.Dispose();
        // Dispose is idempotent; a second release never throws.
        first.Dispose();

        using var second = new DataDirLock(dir.DataDir).Acquire();

        Assert.That(File.Exists(Path.Combine(dir.DataDir, DataDirLock.LockFileName)), Is.True);
    }

    [Test]
    public void A_dead_holders_stamp_is_taken_over()
    {
        using var dir = TempDataDirFixture.Create();
        // An OS-level lock can only be simulated in-process on Windows
        // (flock is per-file-descriptor); the takeover decision reads
        // the stamp alone, so writing a dead-PID stamp proves the rule.
        File.WriteAllText(Path.Combine(dir.DataDir, DataDirLock.StampFileName),
            """{"pid": 999999, "started": "2027-01-01T00:00:00"}""");

        using var lockInstance = new DataDirLock(dir.DataDir);
        lockInstance.Acquire();

        var stamp = File.ReadAllText(Path.Combine(dir.DataDir, DataDirLock.StampFileName));
        Assert.That(stamp, Does.Contain(Environment.ProcessId.ToString()),
            "the stamp is replaced by the new owner");
    }
}
