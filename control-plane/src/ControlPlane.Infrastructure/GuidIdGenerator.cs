using ControlPlane.Kernel.Ports;

namespace ControlPlane.Infrastructure;

/// <summary>
/// Registry entry id generator: uuid4 as 32 lowercase hex characters.
/// </summary>
public sealed class GuidIdGenerator : IIdGenerator
{
    public string NewId() => Guid.NewGuid().ToString("N");
}