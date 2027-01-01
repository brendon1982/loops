namespace ControlPlane.Host.Endpoints;

/// <summary>
/// The heartbeat timing seam for the peers SSE stream: the stream
/// awaits one heartbeat interval of silence per read (an event
/// arriving ends the wait). Production is <see cref="SystemHeartbeatClock"/>;
/// the contract suite injects a fake so the ping deadline is
/// deterministic without real waiting.
/// </summary>
public interface IHeartbeatClock
{
    /// <summary>The interval of silence after which a ping frame is due.</summary>
    TimeSpan HeartbeatInterval { get; }
}

/// <summary>The real heartbeat clock: 15 seconds of silence (the Python constant).</summary>
public sealed class SystemHeartbeatClock : IHeartbeatClock
{
    public TimeSpan HeartbeatInterval => TimeSpan.FromSeconds(BackchannelEndpoints.HeartbeatSeconds);
}