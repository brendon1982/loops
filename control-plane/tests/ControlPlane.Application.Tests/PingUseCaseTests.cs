using ControlPlane.Application.Health;

namespace ControlPlane.Application.Tests;

[TestFixture]
public class PingUseCaseTests
{
    /// <summary>
    /// Hand-written fake port — the injection style every later goal
    /// follows: build the use case against fakes, never production
    /// adapters or the real wall clock.
    /// </summary>
    private sealed class FakeClock : IClock
    {
        public DateTimeOffset UtcNow { get; set; } = new(new DateTime(2027, 1, 1, 0, 0, 0, DateTimeKind.Utc));
    }

    [Test]
    public void Ping_returns_status_and_clock_timestamp()
    {
        var clock = new FakeClock();
        var useCase = new PingUseCase(clock);

        var result = useCase.Ping();

        Assert.That(result.Status, Is.EqualTo("pong"));
        Assert.That(result.Timestamp, Is.EqualTo(clock.UtcNow));
    }
}
