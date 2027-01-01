using ControlPlane.Infrastructure.Locking;

namespace ControlPlane.UnitTests;

/// <summary>
/// The single-writer data-dir lock: acquire stamps the PID file with
/// the wire shape Python reads (lowercase pid/started); a live holder
/// refuses a second acquire with the Python-shaped message; a lock
/// stamped with a dead PID is taken over; release lets the next
/// acquirer in. Contention is simulated by locking the file from the
/// test process itself (the same OS primitive the host uses).
/// </summary>
[TestFixture]
public class DataDirLockTests : RegistryTempDirFixture
{
    [Test]
    public void Acquire_stamps_the_pid_file_with_the_python_wire_shape()
    {
        using var held = new DataDirLock(DataDir).Acquire();

        var stamp = File.ReadAllText(Path.Combine(DataDir, DataDirLock.StampFileName));
        Assert.That(stamp, Does.Contain("\"pid\""));
        Assert.That(stamp, Does.Contain("\"started\""));
        Assert.That(stamp, Does.Not.Contain("\"Pid\""), "Python reads the lowercase keys");
        Assert.That(stamp, Does.Contain(Environment.ProcessId.ToString()));
    }

    [Test]
    public void A_live_holder_refuses_a_second_acquire()
    {
        using var held = new DataDirLock(DataDir).Acquire();

        var error = Assert.Catch<DataDirLockedException>(
            () => new DataDirLock(DataDir).Acquire());

        Assert.That(error, Is.Not.Null);
        Assert.That(error!.Message, Does.StartWith($"Data directory is already in use: {Path.Combine(DataDir, DataDirLock.LockFileName)}"));
        Assert.That(error.Message, Does.Contain($"PID {Environment.ProcessId}"));
        Assert.That(error.Message, Does.Contain("still running"));
    }

    [Test]
    public void Release_lets_the_next_acquirer_in()
    {
        var first = new DataDirLock(DataDir).Acquire();
        first.Dispose();
        // Dispose is idempotent; a second release never throws.
        first.Dispose();

        using var second = new DataDirLock(DataDir).Acquire();

        Assert.That(File.Exists(Path.Combine(DataDir, DataDirLock.LockFileName)), Is.True);
    }

    [Test]
    public void A_dead_holders_stamp_is_taken_over()
    {
        // An OS-level lock can only be simulated in-process on Windows
        // (flock is per-file-descriptor); the takeover decision reads
        // the stamp alone, so writing a dead-PID stamp proves the rule.
        File.WriteAllText(Path.Combine(DataDir, DataDirLock.StampFileName),
            """{"pid": 999999, "started": "2027-01-01T00:00:00"}""");

        using var lockInstance = new DataDirLock(DataDir);
        lockInstance.Acquire();

        var stamp = File.ReadAllText(Path.Combine(DataDir, DataDirLock.StampFileName));
        Assert.That(stamp, Does.Contain(Environment.ProcessId.ToString()),
            "the stamp is replaced by the new owner");
    }

}