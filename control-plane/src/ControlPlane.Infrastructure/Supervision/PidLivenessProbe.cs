using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Runtime.Versioning;
using ControlPlane.Application.Supervision;

namespace ControlPlane.Infrastructure.Supervision;

/// <summary>
/// The production pid-liveness probe — the C# port of the Python
/// <c>pid_is_alive</c> semantics (browser/connhealth.py), NOT a
/// signal-0 probe: on Windows a signal-0 probe is a console Ctrl-C
/// broadcast, never an existence check (docs/windows-os-kill-pitfall.md).
///
/// Windows: a read-only <c>OpenProcess</c> probe. ERROR_INVALID_PARAMETER
/// (87) means the pid no longer exists — OpenProcess rejects dead pids
/// with 87 even for pids the caller may query. Any other open failure
/// cannot distinguish "gone" from "no rights", so it stays on the
/// alive side: the verdict never claims a death that cannot be
/// confirmed. A successfully opened handle is decided by
/// <c>GetExitCodeProcess</c> (STILL_ACTIVE = 259 means alive).
///
/// POSIX: <c>kill(pid, 0)</c> probes existence without signalling;
/// EPERM means the process exists (just not signalable).
/// </summary>
public sealed class PidLivenessProbe : IProcessLivenessProbe
{
    private const uint ProcessQueryLimitedInformation = 0x1000;
    private const int StillActive = 259;
    private const int ErrorInvalidParameter = 87;
    private const int SignalZero = 0;
    private const int EPERM = 1; // POSIX errno: operation not permitted

    public bool IsAlive(int pid)
    {
        try
        {
            return OperatingSystem.IsWindows() ? WindowsAlive(pid) : PosixAlive(pid);
        }
        catch (Exception exc)
        {
            // A probe failure never reads as "dead" — assume alive so
            // a live instance is never reaped on an unknowable verdict.
            Console.Error.WriteLine($"[control-plane] pid liveness probe failed for pid={pid}: {exc.Message}");
            return true;
        }
    }

    [SupportedOSPlatform("windows")]
    private static bool WindowsAlive(int pid)
    {
        var handle = OpenProcess(ProcessQueryLimitedInformation, false, pid);
        if (handle == IntPtr.Zero)
        {
            var error = Marshal.GetLastPInvokeError();
            if (error == ErrorInvalidParameter)
            {
                // The pid no longer exists: 87 is an unambiguous "gone".
                return false;
            }

            // Cannot distinguish "gone" from "no rights": assume alive.
            return true;
        }

        try
        {
            return GetExitCodeProcess(handle, out var exitCode)
                ? exitCode == StillActive
                : true;
        }
        finally
        {
            CloseHandle(handle);
        }
    }

    private static bool PosixAlive(int pid)
    {
        var result = Kill(pid, SignalZero);
        if (result == 0)
        {
            return true;
        }

        var errno = Marshal.GetLastPInvokeError();
        return errno == EPERM; // exists; we just may not signal it
    }

    [DllImport("libc")]
    private static extern int Kill(int pid, int signal);

    [DllImport("kernel32.dll", SetLastError = true)]
    [SupportedOSPlatform("windows")]
    private static extern IntPtr OpenProcess(
        uint access, [MarshalAs(UnmanagedType.Bool)] bool inherit, int pid);

    [DllImport("kernel32.dll", SetLastError = true)]
    [SupportedOSPlatform("windows")]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool GetExitCodeProcess(IntPtr handle, out uint exitCode);

    [DllImport("kernel32.dll")]
    [SupportedOSPlatform("windows")]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool CloseHandle(IntPtr handle);
}

/// <summary>
/// The production monotonic clock for the grace period
/// (<see cref="Environment.TickCount64"/> — monotonic, milliseconds).
/// </summary>
public sealed class MonotonicStopwatchClock : IStopwatchClock
{
    public double MonotonicSeconds => Environment.TickCount64 / 1000.0;
}

/// <summary>
/// The production sleeper for the grace-poll loop: an awaitable
/// <c>Task.Delay</c> (never <c>Thread.Sleep</c> — an anti-pattern per
/// the codified convention), so the caller's cancellation token
/// flows into the wait.
/// </summary>
public sealed class TaskSleeper : ISleeper
{
    public Task SleepSeconds(double seconds, CancellationToken cancellationToken = default) =>
        Task.Delay(TimeSpan.FromSeconds(seconds), cancellationToken);
}
