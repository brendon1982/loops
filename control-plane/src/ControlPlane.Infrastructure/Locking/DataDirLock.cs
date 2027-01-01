using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Runtime.Versioning;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace ControlPlane.Infrastructure.Locking;

/// <summary>
/// Raised when another (verifiably live) control plane holds the data
/// dir's lock. <see cref="Message"/> is the actionable refusal text
/// printed to stderr before exit (the shape the Python plane prints).
/// </summary>
public sealed class DataDirLockedException : Exception
{
    public DataDirLockedException(string message) : base(message)
    {
    }
}

/// <summary>
/// The hard single-writer lock for a data directory — the C# twin of
/// the Python <c>data_dir_lock</c>, honouring the SAME lock files so
/// both planes can never serve one data dir at once:
/// <c>server.lock</c> carries an OS-level advisory lock over the whole
/// file (LockFileEx on Windows, flock on POSIX; contents unused) and
/// <c>server.pid</c> carries the owning PID + start time as metadata
/// (kept outside the locked file because Windows byte-range locks
/// deny even reads while a holder is alive). Contention takes over
/// only when the stamped holder PID is verifiably dead; a live holder
/// is never stolen from.
/// </summary>
public sealed class DataDirLock : IDisposable
{
    public const string LockFileName = "server.lock";
    public const string StampFileName = "server.pid";

    private readonly string _lockPath;
    private readonly string _stampPath;
    private FileStream? _lockFile;
    private bool _disposed;

    public DataDirLock(string dataDir)
    {
        Directory.CreateDirectory(dataDir);
        _lockPath = Path.Combine(dataDir, LockFileName);
        _stampPath = Path.Combine(dataDir, StampFileName);
    }

    /// <summary>
    /// Acquires the lock for this process; throws
    /// <see cref="DataDirLockedException"/> when a live holder owns
    /// the data dir. Release via <see cref="Dispose"/> (idempotent).
    /// </summary>
    public DataDirLock Acquire()
    {
        var handle = TryOsLock();
        if (handle is not null)
        {
            _lockFile = handle;
            WriteStamp(Environment.ProcessId);
            return this;
        }

        // Contention: consult the stamp (plain metadata read, never the
        // locked file itself — on Windows the lock denies even reads).
        var stamp = ReadStamp();
        if (stamp is { } && !PidAlive(stamp.Pid))
        {
            handle = TryOsLock();
            if (handle is not null)
            {
                _lockFile = handle;
                WriteStamp(Environment.ProcessId);
                return this;
            }

            // A concurrent starter just took the lock: fall through to
            // the refusal rather than racing them.
        }

        throw new DataDirLockedException(TakeoverMessage(stamp));
    }

    // -- OS lock primitives -------------------------------------------------

    private FileStream? TryOsLock()
    {
        try
        {
            // Windows cannot lock a zero-length file region: the EOF
            // lock byte only exists once the file has content. Size it
            // up before the lock attempt; contents are never used.
            using (var sizeUp = new FileStream(_lockPath, FileMode.OpenOrCreate, FileAccess.Write, FileShare.ReadWrite))
            {
                if (sizeUp.Length == 0)
                {
                    sizeUp.SetLength(1);
                }
            }

            // Share.Delete allows a dead holder's unflushed delete-pending
            // state to clear; the LockFileEx below is the real exclusion.
            var file = new FileStream(_lockPath, FileMode.Open, FileAccess.ReadWrite, FileShare.ReadWrite | FileShare.Delete);
            if (OperatingSystem.IsWindows())
            {
                if (!TryLockFileEx(file))
                {
                    file.Dispose();
                    return null;
                }
            }
            else
            {
                if (!TryFlock(file))
                {
                    file.Dispose();
                    return null;
                }
            }

            return file;
        }
        catch (Exception exc) when (exc is IOException
            || exc is UnauthorizedAccessException
            || exc is PlatformNotSupportedException)
        {
            // The platform lock probe failed unexpectedly: treat as
            // contention (never run two planes on a guess).
            Console.Error.WriteLine($"[control-plane] data dir lock probe failed: {exc.Message}");
            return null;
        }
    }

    [SupportedOSPlatform("windows")]
    private bool TryLockFileEx(FileStream file)
    {
        var handle = file.SafeFileHandle.DangerousGetHandle();
        // LockFileEx dereferences lpOverlapped — a NULL pointer crashes
        // the process; the struct's contents are never used, but the
        // address must be valid. Contention surfaces as FALSE with
        // ERROR_LOCK_VIOLATION (33).
        var overlapped = new OVERLAPPED();
        return LockFileEx(handle, LOCKFILE_EXCLUSIVE_LOCK | LOCKFILE_FAIL_IMMEDIATELY,
            0, 0, 0xFFFFFFFF, ref overlapped);
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct OVERLAPPED
    {
        public IntPtr Internal;
        public IntPtr InternalHigh;
        public uint Offset;
        public uint OffsetHigh;
        public IntPtr Event;
    }

    private bool TryFlock(FileStream file)
    {
        // POSIX path: non-blocking exclusive flock via the system
        // libc. flock(2) is libc, not libdl — resolve the real handle
        // from the loaded process, then the symbol through it (the
        // .NET interop default does not consult the global namespace
        // reliably on glibc).
        try
        {
            var libHandle = NativeLibrary.Load("libc.so.6");
            var flockPtr = NativeLibrary.GetExport(libHandle, "flock");
            var flock = Marshal.GetDelegateForFunctionPointer<flockDelegate>(flockPtr);
            var fd = file.SafeFileHandle.DangerousGetHandle().ToInt32();
            return flock(fd, LOCK_EX | LOCK_NB) == 0;
        }
        catch (Exception exc) when (exc is DllNotFoundException
            || exc is EntryPointNotFoundException
            || exc is BadImageFormatException)
        {
            Console.Error.WriteLine($"[control-plane] flock unavailable: {exc.Message}");
            return false;
        }
    }

    private delegate int flockDelegate(int fd, int operation);

    private const uint LOCKFILE_FAIL_IMMEDIATELY = 0x0001;
    private const uint LOCKFILE_EXCLUSIVE_LOCK = 0x0002;
    private const int LOCK_EX = 2;
    private const int LOCK_NB = 4;

    [DllImport("kernel32.dll", SetLastError = true)]
    [SupportedOSPlatform("windows")]
    private static extern bool LockFileEx(
        IntPtr hFile, uint dwFlags, uint dwReserved,
        uint nNumberOfBytesToLockLow, uint nNumberOfBytesToLockHigh,
        ref OVERLAPPED lpOverlapped);

    // -- PID liveness and stamp ---------------------------------------------

    private static bool PidAlive(int pid)
    {
        try
        {
            using var process = Process.GetProcessById(pid);
            // HasExited throws on a process we lack rights to query —
            // a rights problem must never read as "dead".
            return !process.HasExited;
        }
        catch (ArgumentException)
        {
            // No such process (GetProcessById raises this, not
            // InvalidOperationException, for a missing id).
            return false;
        }
        catch (Exception)
        {
            // Cannot probe (rights, etc.): assume alive so a live
            // holder is never stolen from.
            return true;
        }
    }

    private PidStamp? ReadStamp()
    {
        try
        {
            var data = JsonSerializer.Deserialize<JsonElement>(File.ReadAllText(_stampPath));
            if (data.ValueKind == JsonValueKind.Object
                && data.TryGetProperty("pid", out var pid)
                && pid.TryGetInt32(out var pidValue))
            {
                var started = data.TryGetProperty("started", out var s) && s.ValueKind == JsonValueKind.String
                    ? s.GetString()
                    : null;
                return new PidStamp(pidValue, started);
            }
        }
        catch (Exception)
        {
            // Missing/corrupt stamp is metadata, never fatal.
        }

        return null;
    }

    private void WriteStamp(int pid)
    {
        var stamp = new PidStamp(pid, DateTime.Now.ToString("yyyy-MM-ddTHH:mm:ss"));
        try
        {
            File.WriteAllText(_stampPath, JsonSerializer.Serialize(stamp));
        }
        catch (IOException)
        {
            // Best-effort metadata; the OS lock is the real primitive.
        }
    }

    private string TakeoverMessage(PidStamp? stamp)
    {
        var holder = "unknown holder";
        var since = string.Empty;
        if (stamp is { } s)
        {
            holder = $"PID {s.Pid}";
            if (!string.IsNullOrEmpty(s.Started))
            {
                since = $" since {s.Started}";
            }
        }

        return string.Join('\n',
            $"Data directory is already in use: {_lockPath}",
            $"  Locked by {holder}{since} (that server process is still running).",
            "  Start this server against a different data directory, e.g.:",
            "    --data-dir <other path>",
            "  or run a named instance, e.g.:",
            "    --instance <name>",
            "");
    }

    public void Dispose()
    {
        if (_disposed)
        {
            return;
        }

        _disposed = true;
        try
        {
            _lockFile?.Dispose();
        }
        catch (IOException)
        {
            // Release is best-effort: the OS drops the lock on exit anyway.
        }

        _lockFile = null;
    }

    // Wire shape must match Python's stamp file exactly (lowercase
    // "pid"/"started") so either plane can read the other's stamp.
    private sealed record PidStamp(
        [property: JsonPropertyName("pid")] int Pid,
        [property: JsonPropertyName("started")] string? Started);
}
