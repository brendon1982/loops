using ControlPlane.Application.Supervision;
using ControlPlane.Infrastructure.Supervision;

namespace ControlPlane.Host.Registration;

/// <summary>
/// Test-only spawner (set via <c>CONTROL_PLANE_STUB_SPAWN</c>): spawns
/// the configured stub executable with the derived argv appended
/// verbatim. The stub exits on stdin close (the host's redirected
/// pipe), so stop's graceful kill plus the pipe-close race is
/// deterministic enough for the contract flow without ever booting
/// a real workspace server.
/// </summary>
internal sealed class StubSpawnAdapter : IProcessSpawner
{
    private readonly string _stubPath;

    public StubSpawnAdapter(string stubPath) => _stubPath = stubPath;

    public SupervisedProcess Spawn(IReadOnlyList<string> argv)
    {
        var startInfo = new System.Diagnostics.ProcessStartInfo(_stubPath)
        {
            UseShellExecute = false,
            RedirectStandardInput = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            CreateNoWindow = true,
        };
        if (OperatingSystem.IsWindows())
        {
            startInfo.CreateNewProcessGroup = true;
        }

        foreach (var argument in argv)
        {
            startInfo.ArgumentList.Add(argument);
        }

        var process = System.Diagnostics.Process.Start(startInfo)
            ?? throw new InvalidOperationException($"Failed to start stub: {_stubPath}");
        // Keep the stub alive until the host stops it: its exit path is
        // the redirected stdin pipe closing when the process dies.
        _ = process.StandardInput;
        return new SupervisedProcess(process.Id, new ProcessAdapter(process));
    }
}