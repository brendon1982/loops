using ControlPlane.Kernel.Ports;

namespace ControlPlane.Kernel.TestHarnesses.Fixtures;

/// <summary>
/// Virtual wall clock for tests, starting at a fixed instant. Tests
/// never poke raw fields: they advance the clock with
/// natural-language methods (<see cref="AddOneHour"/>,
/// <see cref="AddMinutes"/>, <see cref="Advance"/>), each of which
/// moves BOTH views (<see cref="UtcNow"/> and <see cref="NowUnixSeconds"/>)
/// consistently — both derive from the same virtual instant.
/// </summary>
public sealed class FakeClock : IClock
{
    private DateTimeOffset _now = new(new DateTime(2027, 1, 1, 0, 0, 0, DateTimeKind.Utc));

    public DateTimeOffset UtcNow => _now;

    public double NowUnixSeconds => _now.UtcTicks / (double)TimeSpan.TicksPerSecond;

    /// <summary>Advance the clock (both views move together).</summary>
    public void Advance(TimeSpan delta) => _now += delta;

    public void AddOneHour() => Advance(TimeSpan.FromHours(1));

    public void AddMinutes(double minutes) => Advance(TimeSpan.FromMinutes(minutes));
}