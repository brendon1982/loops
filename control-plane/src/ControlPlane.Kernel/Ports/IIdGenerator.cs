namespace ControlPlane.Kernel.Ports;

/// <summary>
/// Port generating registry entry ids: uuid4 hex (32 lowercase
/// characters). Kept behind a port so unit tests can inject a fixed
/// sequence.
/// </summary>
public interface IIdGenerator
{
    string NewId();
}
