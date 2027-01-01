using ControlPlane.Application.Health;

namespace ControlPlane.Infrastructure;

/// <summary>
/// Production clock adapter. Tests inject their own fake instead
/// (never the real wall clock) — per the repo's clock-seam discipline.
/// </summary>
public sealed class SystemClock : IClock
{
    public DateTimeOffset UtcNow => DateTimeOffset.UtcNow;
}
