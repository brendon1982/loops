namespace ControlPlane.Application.Health;

/// <summary>
/// Port providing the current timestamp. Implemented by an
/// infrastructure adapter (or a fake in tests) — the application
/// layer never depends on a concrete clock.
/// </summary>
public interface IClock
{
    DateTimeOffset UtcNow { get; }
}

/// <summary>
/// Seed use case that proves the wiring: the host's health endpoint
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
