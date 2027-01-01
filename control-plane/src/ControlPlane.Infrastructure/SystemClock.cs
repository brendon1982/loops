using ControlPlane.Kernel.Ports;

namespace ControlPlane.Infrastructure;

/// <summary>
/// Production clock adapter. Both views derive from a single reading
/// of the system clock, so they can never disagree; the Unix-seconds
/// view is the ticks-per-second division (no millisecond rounding).
/// Tests inject their own fake instead (never the real wall clock) —
/// per the repo's clock-seam discipline.
/// </summary>
public sealed class SystemClock : IClock
{
    public DateTimeOffset UtcNow => DateTimeOffset.UtcNow;

    public double NowUnixSeconds => UtcNow.Ticks / (double)TimeSpan.TicksPerSecond;
}