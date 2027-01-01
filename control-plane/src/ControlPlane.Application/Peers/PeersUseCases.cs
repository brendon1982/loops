using ControlPlane.Application.Supervision;
using ControlPlane.Application.Workspaces;

namespace ControlPlane.Application.Peers;

/// <summary>
/// The back-channel peer list (the C# twin of the Python plane's
/// <c>_peers_snapshot</c>): every registry entry EXCEPT the caller's,
/// as <c>{id, name, port, running}</c> records. <c>running</c> is the
/// supervision layer's pid-liveness answer.
///
/// Also owns the broadcast policy: a successful create / update /
/// delete / instance start-that-runs / instance stop asks every live
/// channel to build a fresh FULL snapshot and publishes it as
/// <c>peers_updated</c> (replace-wholesale semantics, never diffs).
/// A failed publish never breaks the mutation that already succeeded —
/// it is logged at debug and swallowed.
/// </summary>
public sealed class PeersUseCases
{
    /// <summary>The event type of a broadcast frame.</summary>
    public const string UpdatedEventType = "peers_updated";

    private readonly WorkspaceUseCases _workspaces;
    private readonly IInstanceRunningProbe _runningProbe;
    private readonly IPeersEventStream _bus;
    private readonly ILog _log;

    public PeersUseCases(
        WorkspaceUseCases workspaces,
        IInstanceRunningProbe runningProbe,
        IPeersEventStream bus,
        ILog log)
    {
        _workspaces = workspaces;
        _runningProbe = runningProbe;
        _bus = bus;
        _log = log;
    }

    /// <summary>
    /// The peer records for one workspace's page: every entry except
    /// the caller's, in registry (name) order.
    /// </summary>
    public async Task<IReadOnlyList<PeerRecord>> Snapshot(string excludeId,
        CancellationToken cancellationToken = default)
    {
        var entries = await _workspaces.List(cancellationToken);
        return entries
            .Where(entry => entry.Id != excludeId)
            .Select(entry => new PeerRecord(
                entry.Id,
                entry.Name,
                entry.Port,
                _runningProbe.IsRunning(entry.Id)))
            .ToList();
    }

    /// <summary>
    /// Broadcasts a fresh FULL snapshot to every open stream. Only
    /// ids with an open stream are asked to build a snapshot; a
    /// channel whose publish fails is skipped, never fatal.
    /// </summary>
    public async Task BroadcastPeersUpdated(CancellationToken cancellationToken = default)
    {
        foreach (var channel in _bus.Channels)
        {
            try
            {
                _bus.Publish(channel, new PeerEvent(
                    UpdatedEventType, new { peers = await Snapshot(channel, cancellationToken) }));
            }
            catch (Exception exc)
            {
                _log.Debug(exc, "peers_updated publish for '{WorkspaceId}' failed", channel);
            }
        }
    }
}