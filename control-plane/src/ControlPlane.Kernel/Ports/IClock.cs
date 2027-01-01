namespace ControlPlane.Kernel.Ports;

/// <summary>
/// The wall-clock time source, exposed as two views of the same
/// instant: a <see cref="DateTimeOffset"/> and Unix seconds. Both
/// views must always agree — implementations derive one from the
/// other, never read the source twice.
/// </summary>
public interface IClock
{
    DateTimeOffset UtcNow { get; }

    /// <summary>The same instant as <see cref="UtcNow"/>, in seconds since the Unix epoch.</summary>
    double NowUnixSeconds { get; }
}