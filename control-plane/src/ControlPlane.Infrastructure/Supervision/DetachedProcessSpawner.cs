using System.Diagnostics;
using System.Runtime.InteropServices;
using ControlPlane.Application.Supervision;

namespace ControlPlane.Infrastructure.Supervision;

/// <summary>
/// The production spawn adapter: the ONLY place a workspace instance
/// process is spawned. Each instance is launched detached — its own
/// process group on Windows (<c>CREATE_NEW_PROCESS_GROUP</c>, the
/// managed <see cref="ProcessStartInfo"/> knob), a new session/process
/// group on POSIX (<c>POSIX_SPAWN_SETSID</c> through a
/// <c>posix_spawnp</c> file-actions struct; .NET has no managed
/// setsid flag) — so a console Ctrl-C broadcast from the control plane
/// (or a sibling workspace) cannot reach it and stopping one instance
/// cannot signal its siblings (the Windows console-broadcast pitfall,
/// see docs/windows-os-kill-pitfall.md).
/// </summary>
public sealed class DetachedProcessSpawner : IProcessSpawner
{
    public SupervisedProcess Spawn(IReadOnlyList<string> argv)
    {
        if (argv.Count == 0)
        {
            throw new ArgumentException("argv must not be empty.", nameof(argv));
        }

        // The if/else (not a ternary) so the platform analyzer can see
        // the OS guard on the Windows-only spawn path.
        Process process;
        if (OperatingSystem.IsWindows())
        {
            process = SpawnWindows(argv);
        }
        else
        {
            process = SpawnPosix(argv);
        }
        return new SupervisedProcess(process.Id, new ProcessAdapter(process));
    }

    [System.Runtime.Versioning.SupportedOSPlatform("windows")]
    private static Process SpawnWindows(IReadOnlyList<string> argv)
    {
        var startInfo = new ProcessStartInfo(argv[0])
        {
            UseShellExecute = false,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            CreateNoWindow = true,
            CreateNewProcessGroup = true,
        };
        for (var index = 1; index < argv.Count; index++)
        {
            startInfo.ArgumentList.Add(argv[index]);
        }

        return Process.Start(startInfo)
            ?? throw new InvalidOperationException($"Failed to start: {argv[0]}");
    }

    private static Process SpawnPosix(IReadOnlyList<string> argv)
    {
        // The managed API cannot request a new session, so the spawn
        // goes through posix_spawnp with a file-actions struct that
        // carries POSIX_SPAWN_SETSID; the returned pid is wrapped in a
        // managed Process for the supervision surface. The instance's
        // console output is captured by server.py's own log, so no
        // stream attachment is needed here.
        var pid = PosixSpawns(argv, PosixSpawnSetsid);
        var process = Process.GetProcessById(pid);
        process.EnableRaisingEvents = true;
        return process;
    }

    // -- POSIX interop --------------------------------------------------------

    // POSIX_SPAWN_SETSID: run the child in a new session (the
    // start_new_session equivalent). File-actions struct layout per
    // the Open Group spec: _flags/_spaarespv/_pad followed by one
    // pointer-sized slot; the spawn attributes stay NULL so the
    // struct is exactly this size.
    private const int PosixSpawnSetsid = 0x00000001;
    private const int FileActionsSize = 4 * 8; // 32-bit int + 3 pad bytes + one pointer-sized slot (x64)

    private static int PosixSpawns(IReadOnlyList<string> argv, int flags)
    {
        var actions = Marshal.AllocHGlobal(FileActionsSize);
        try
        {
            Marshal.WriteInt32(actions, flags);
            var argvArray = argv.ToArray();
            var pidOut = Marshal.AllocHGlobal(IntPtr.Size);
            try
            {
                var result = posix_spawnp(pidOut, argv[0], actions, IntPtr.Zero,
                    argvArray, IntPtr.Zero);
                if (result != 0)
                {
                    throw new InvalidOperationException(
                        $"posix_spawnp failed ({result}) for: {string.Join(' ', argv)}");
                }

                return Marshal.ReadInt32(pidOut);
            }
            finally
            {
                Marshal.FreeHGlobal(pidOut);
            }
        }
        finally
        {
            Marshal.FreeHGlobal(actions);
        }
    }

    [DllImport("libc", EntryPoint = "posix_spawnp")]
    private static extern int posix_spawnp(
        IntPtr pidOut, string file, IntPtr fileActions, IntPtr attr,
        string[] argv, IntPtr env);
}

/// <summary>
/// The supervision surface over one spawned <see cref="Process"/>.
/// NOTE: on Windows .NET <see cref="Kill"/> and Python's
/// <c>terminate()</c> are both hard kills (TerminateProcess) — the
/// documented, accepted asymmetry versus the Python plane's
/// SIGTERM-style graceful request; do not "improve" it. Parity first.
/// </summary>
public sealed class ProcessAdapter : ISupervisedProcess
{
    private readonly Process _process;

    public ProcessAdapter(Process process)
    {
        _process = process;
    }

    public int Pid => _process.Id;

    public int? ExitCode => _process.HasExited ? _process.ExitCode : null;

    public void RequestGracefulStop()
    {
        if (!_process.HasExited)
        {
            _process.Kill(entireProcessTree: false);
        }
    }

    public void Kill()
    {
        if (!_process.HasExited)
        {
            _process.Kill(entireProcessTree: false);
        }
    }

    public int? WaitExited(double timeoutSeconds) =>
        _process.WaitForExit(TimeSpan.FromSeconds(timeoutSeconds))
            ? _process.ExitCode
            : null;
}
