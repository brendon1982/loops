using ControlPlane.Application.Peers;

namespace ControlPlane.Kernel.TestHarnesses.Fixtures;

/// <summary>
/// A fake port probe: every scanned port is free unless listed busy.
/// No port is ever bound.
/// </summary>
public sealed class FakePortProbe : IPortProbe
{
    /// <summary>Ports the probe reports busy (a bind would fail).</summary>
    public HashSet<int> Busy { get; } = [];

    /// <summary>Every port the probe was asked about, in order.</summary>
    public List<int> Probed { get; } = [];

    public bool IsFree(int port)
    {
        Probed.Add(port);
        return !Busy.Contains(port);
    }
}
