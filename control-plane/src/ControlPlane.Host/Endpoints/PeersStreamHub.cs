using System.Net.ServerSentEvents;
using System.Runtime.CompilerServices;
using System.Text.Json;
using ControlPlane.Application.Peers;
using ControlPlane.Application.Supervision;

namespace ControlPlane.Host.Endpoints;

/// <summary>
/// The heartbeat deadline seam for the peers SSE stream: the stream
/// awaits one heartbeat interval per bus read; crossing that deadline
/// with nothing queued is the "silence" condition that emits the ping
/// comment frame. Production is <see cref="SystemPeersEventClock"/>;
/// the contract suite injects a fake so the deadline is deterministic
/// without real waiting (interval: <see cref="IHeartbeatClock"/>).
/// </summary>
public interface IPeersEventClock
{
    /// <summary>
    /// A token cancelled one heartbeat interval from now; cancellation
    /// of the returned token (with the client still connected) means
    /// "one interval of silence — emit the ping frame".
    /// </summary>
    CancellationToken WaitingToken();
}

/// <summary>
/// The real event clock: each wait gets a cancellation source
/// cancelled after one <see cref="IHeartbeatClock"/> interval (the
/// deadline driver the stream's read loop always had).
/// </summary>
public sealed class SystemPeersEventClock : IPeersEventClock
{
    private readonly IHeartbeatClock _heartbeat;

    public SystemPeersEventClock(IHeartbeatClock heartbeat) => _heartbeat = heartbeat;

    /// <inheritdoc />
    public CancellationToken WaitingToken()
    {
        var deadline = new CancellationTokenSource();
        deadline.CancelAfter(_heartbeat.HeartbeatInterval);
        return deadline.Token;
    }
}

/// <summary>
/// Shapes the peers SSE stream as the framework's SSE items: one
/// <see cref="SseItem{T}"/> per bus event and one ping comment frame
/// per heartbeat of silence, serialized through the framework writer
/// (net10.0's <c>SseFormatter</c> emits <c>event: &lt;type&gt;\ndata:
/// &lt;text&gt;\n\n</c>, and a comment-only item <c>: ping\n\n</c> —
/// byte-identical to the frames the Python handler writes, per
/// docs/control-plane-api.md).
///
/// The bus subscription is established BEFORE the first snapshot item
/// is yielded, so no update can slip between snapshot and
/// subscription; a briefly-duplicate snapshot is harmless because
/// frames are replace-wholesale. The heartbeat deadline comes from
/// the injected <see cref="IPeersEventClock"/> seam.
/// </summary>
public sealed class PeersStreamHub
{
    private readonly IPeersEventStream _bus;
    private readonly IPeersEventClock _eventClock;

    public PeersStreamHub(IPeersEventStream bus, IPeersEventClock eventClock)
    {
        _bus = bus;
        _eventClock = eventClock;
    }

    /// <summary>
    /// The stream for one workspace id: the first item is the full
    /// peers snapshot, then one item per bus event, with a ping
    /// comment frame after each <see cref="IHeartbeatClock"/> interval
    /// of silence. Ends on client disconnect, bus shutdown, or a
    /// write failure to the gone client.
    /// </summary>
    /// <remarks>
    /// A C# iterator cannot yield inside a catch-guarded try, so the
    /// client-gone swallow lives at the write site
    /// (<c>PinnedHeaderResult</c> in BackchannelEndpoints.cs): a write
    /// to a gone client surfaces there as the framework writer's
    /// fault, logged and ended calmly.
    /// </remarks>
    public async IAsyncEnumerable<SseItem<string>> StreamAsync(
        string id, object snapshot,
        [EnumeratorCancellation] CancellationToken requestAborted)
    {
        await foreach (var item in
            ItemsAsync(id, snapshot, requestAborted).WithCancellation(requestAborted))
        {
            yield return item;
        }
    }

    private async IAsyncEnumerable<SseItem<string>> ItemsAsync(
        string id, object snapshot,
        [EnumeratorCancellation] CancellationToken requestAborted)
    {
        // Subscribe BEFORE yielding the snapshot (the ordering the
        // contract doc pins; see the class remarks).
        await using var subscription = _bus.Subscribe(id, requestAborted);

        var data = JsonSerializer.Serialize(snapshot, PeerFrameJson);
        yield return new SseItem<string>(data, "peers_snapshot");

        while (!requestAborted.IsCancellationRequested)
        {
            // The read waits up to one heartbeat of silence: an event
            // arrives, or the deadline crossing is "silence" — a ping
            // comment frame (the item carries only the comment text;
            // the framework writer emits " ping" as ": ping\n\n").
            // The read's outcome is captured exactly once, at the
            // exception site: the deadline token is a CancelAfter
            // token that can fire at any later instant, so branching
            // on it after the catch would decide from drifted state.
            // (The yields stay outside the try/catch: a C# iterator
            // may not yield inside a catch-guarded try.)
            var deadline = _eventClock.WaitingToken();
            var outcome = ReadOutcome.Event;
            PeerEvent? peerEvent = null;
            try
            {
                peerEvent = await subscription.ReadAsync(deadline);
            }
            catch (OperationCanceledException)
            {
                // The one-shot capture: read both tokens in this same
                // instant. Deadline crossed with the client still
                // connected → Deadline; request-aborted (or an
                // unexplained cancellation — the current bus never
                // produces one) → Aborted, which ends the stream.
                outcome = deadline.IsCancellationRequested
                          && !requestAborted.IsCancellationRequested
                    ? ReadOutcome.Deadline
                    : ReadOutcome.Aborted;
            }

            if (outcome == ReadOutcome.Deadline)
            {
                // Heartbeat deadline crossed with no event: ping.
                yield return new SseItem<string>(" ping", eventType: null);
                continue;
            }

            if (outcome == ReadOutcome.Aborted || peerEvent is null)
            {
                // Stream end: the request aborted (or an unexplained
                // cancellation), the bus was shut down, or the channel
                // closed — exit instead of waiting out the heartbeat.
                yield break;
            }

            yield return new SseItem<string>(
                JsonSerializer.Serialize(peerEvent.Payload, PeerFrameJson),
                peerEvent.Type);
        }
    }

    /// <summary>
    /// One bus-read outcome, captured exactly once at the read site
    /// (see <see cref="ItemsAsync"/>); the loop's branches read the
    /// capture, never the deadline token again.
    /// </summary>
    private enum ReadOutcome
    {
        /// <summary>The read completed: an event was delivered (or null for bus end).</summary>
        Event,

        /// <summary>The heartbeat deadline crossed with no event queued.</summary>
        Deadline,

        /// <summary>
        /// The request token was aborted (or an unexplained
        /// cancellation surfaced); the stream ends.
        /// </summary>
        Aborted,
    }

    // The frame data shape the Python handler writes (snake_case).
    private static readonly JsonSerializerOptions PeerFrameJson = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
    };
}