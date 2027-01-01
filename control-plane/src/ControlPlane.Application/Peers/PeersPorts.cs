namespace ControlPlane.Application.Peers;

/// <summary>
/// One peer record as the host serves it: <c>{id, name, port, running}</c> —
/// every registry entry except the caller's. <c>running</c> is the
/// supervision layer's pid-liveness answer for the entry.
/// </summary>
public sealed record PeerRecord(string Id, string Name, long Port, bool Running);

/// <summary>
/// One event on a channel: the event type name (<c>peers_updated</c>)
/// plus the pre-built frame payload. The first event of a stream
/// (<c>peers_snapshot</c>) is NOT published through the bus — the
/// stream writer subscribes first and then writes the snapshot itself,
/// the ordering that closes the slip-between-snapshot-and-subscribe
/// race.
/// </summary>
public sealed record PeerEvent(string Type, object Payload);

/// <summary>
/// One open subscription to a channel. The stream writer awaits
/// <see cref="ReadAsync"/> for events; cancellation (client disconnect
/// or control-plane shutdown) surfaces as
/// <see cref="OperationCanceledException"/>.
/// </summary>
public interface IPeersSubscription : IAsyncDisposable
{
    /// <summary>
    /// The next event, or <c>null</c> once the stream should end
    /// (shutdown was requested or the channel closed).
    /// </summary>
    Task<PeerEvent?> ReadAsync(CancellationToken cancellationToken);
}

/// <summary>
/// The in-memory peers event bus (the port the Python back-channel's
/// module-level <c>EventBus</c> plays). Production is
/// <see cref="PeersEventBus"/> (per-channel unbounded channels — the
/// Python queues are unbounded too; a slow consumer never stalls a
/// publisher); tests inject fakes.
/// </summary>
public interface IPeersEventStream
{
    /// <summary>
    /// Registers a new subscriber on the channel. The subscription is
    /// live the moment this returns — the caller writes its first
    /// snapshot AFTER subscribing, so no update can slip between the
    /// snapshot and the subscription.
    /// </summary>
    IPeersSubscription Subscribe(string channel, CancellationToken shutdown);

    /// <summary>The channels with at least one live subscriber.</summary>
    IReadOnlyList<string> Channels { get; }

    /// <summary>
    /// Delivers one event to every subscriber of the channel; a
    /// subscriber that cannot receive is skipped, never fatal.
    /// </summary>
    void Publish(string channel, PeerEvent peerEvent);

    /// <summary>
    /// Asks every open stream to exit promptly (the control plane's
    /// shutdown path). Safe to call more than once.
    /// </summary>
    void RequestShutdown();
}