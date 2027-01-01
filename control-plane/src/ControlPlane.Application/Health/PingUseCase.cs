using ControlPlane.Kernel.Ports;

namespace ControlPlane.Application.Health;

/// <summary>
/// Seed use case that proves the wiring: the host's health surface
/// calls this through the interface, and tests inject a fake clock.
/// </summary>
public sealed class PingUseCase
{
    private readonly IClock _clock;

    public PingUseCase(IClock clock)
    {
        _clock = clock;
    }

    public PingResult Ping() => new("pong", _clock.UtcNow);
}

public sealed record PingResult(string Status, DateTimeOffset Timestamp);
