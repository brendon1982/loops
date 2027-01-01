namespace ControlPlane.Kernel.Ports;

/// <summary>
/// The registry's timestamp source: wall-clock seconds since the Unix
/// epoch (the same seam the Python store uses). Named distinctly from
/// the health layer's <c>IClock</c> — different shape, different
/// consumer, both shared contracts of the kernel.
/// </summary>
public interface IRegistryClock
{
    double NowUnixSeconds { get; }
}
