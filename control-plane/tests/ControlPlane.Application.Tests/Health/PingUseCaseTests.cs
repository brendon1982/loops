using ControlPlane.Application.Health;
using ControlPlane.Kernel.TestHarnesses.Clocks;
using ControlPlane.Kernel.TestHarnesses.Ports;
using ControlPlane.Kernel.TestHarnesses.Shell;
using ControlPlane.Kernel.TestHarnesses.Supervision;
using ControlPlane.Kernel.TestHarnesses.Testing;
using ControlPlane.Kernel.TestHarnesses.Workspaces;

namespace ControlPlane.Application.Tests.Health;

[TestFixture]
public class PingUseCaseTests
{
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
