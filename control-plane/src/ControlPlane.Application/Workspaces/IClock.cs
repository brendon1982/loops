namespace ControlPlane.Application.Workspaces;

/// <summary>
/// The registry's timestamp source: wall-clock seconds since the Unix
/// epoch (the same seam the Python store uses). Kept separate from the
/// health layer's <c>IClock</c> — different shape, different consumer.
/// </summary>
public interface IClock
{
    double NowUnixSeconds { get; }
}
