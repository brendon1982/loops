using ControlPlane.Application.Workspaces;

namespace ControlPlane.Infrastructure;

/// <summary>
/// Registry timestamp source: wall-clock seconds since the Unix epoch
/// (the same seam shape as the Python store's clock).
/// </summary>
public sealed class UnixTimestampClock : IClock
{
    public double NowUnixSeconds => DateTimeOffset.UtcNow.ToUnixTimeMilliseconds() / 1000.0;
}

/// <summary>
/// Registry entry id generator: uuid4 as 32 lowercase hex characters.
/// </summary>
public sealed class GuidIdGenerator : IIdGenerator
{
    public string NewId() => Guid.NewGuid().ToString("N");
}
