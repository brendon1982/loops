using ControlPlane.Application.Supervision;
using ControlPlane.Infrastructure.Supervision;

namespace ControlPlane.Host.Registration;

/// <summary>
/// Test-only spawner (set via <c>CONTROL_PLANE_STUB_LISTENER</c> by the
/// pid-parity contract test): spawns the real interpreter running the
/// listening stub, preserving the derived argv's <c>--port</c> so the
/// stub binds the entry's port and the tracked pid can be compared
/// against the OS listener. The stub serves until the plane stops it
/// (hard kill on Windows). Production never sets the gate.
/// </summary>
internal static class StubListenerSpawn
{
    /// <summary>
    /// The <c>--port</c> value of a derived argv (the entry's port),
    /// or <c>"0"</c> when the argv carries none.
    /// </summary>
    public static string PortOf(IReadOnlyList<string> argv)
    {
        var index = -1;
        for (var i = 0; i < argv.Count; i++)
        {
            if (argv[i] == "--port")
            {
                index = i;
                break;
            }
        }

        return index >= 0 && index + 1 < argv.Count ? argv[index + 1] : "0";
    }

    public static SupervisedProcess Spawn(
        IReadOnlyList<string> argv, string listenerPath, string interpreter)
    {
        var port = PortOf(argv);
        var spawnArgv = new List<string> { interpreter, listenerPath, "--port", port };
        return new DetachedProcessSpawner().Spawn(spawnArgv);
    }
}