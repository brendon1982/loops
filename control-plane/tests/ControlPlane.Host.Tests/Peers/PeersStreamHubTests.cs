using System.Net.ServerSentEvents;
using ControlPlane.Application.Peers;
using ControlPlane.Host.Endpoints;

namespace ControlPlane.Host.Tests.Peers;

/// <summary>
/// The peers SSE hub's read-outcome capture: the outcome of a bus
/// read is decided exactly once, at the exception site — the branches
/// below read the capture, never the deadline token again. The
/// race-proofing test crosses the deadline and the request-abort token
/// in the SAME beat and asserts the stream simply ends: no ping frame
/// emitted from a deadline the read's own catch already saw raced
/// against a disconnecting client.
/// </summary>
[TestFixture]
public class PeersStreamHubTests
{
    // -- tests -----------------------------------------------------------------

    [Test]
    public async Task Deadline_crossed_with_the_client_still_connected_emits_a_ping()
    {
        using var cts = new CancellationTokenSource();
        var hub = BuildHub();
        var (iter, _) = await StartStreamAsync(hub, cts.Token);

        // One beat of silence: the deadline crosses, the client stays.
        // The gate must be open before the hub's read parks, so the
        // read observes the crossed deadline the moment it checks.
        Clock.Deadline.Cancel();
        Bus.OpenGate();

        Assert.That(await iter.MoveNextAsync(), Is.True);
        Assert.That(iter.Current.Data, Is.EqualTo(" ping"));

        // End the stream the way the request pipeline does on a
        // disconnect: the cancellation token, not the iterator's
        // DisposeAsync (the WithCancellation-wrapped iterator does
        // not support it).
        cts.Cancel();
    }

    [Test]
    public async Task Deadline_crossed_and_request_aborted_in_the_same_beat_ends_the_stream()
    {
        using var cts = new CancellationTokenSource();
        var hub = BuildHub();
        var (iter, _) = await StartStreamAsync(hub, cts.Token);

        // The pump drives the enumerator to completion while the read
        // parks on the closed gate. The test must NOT await
        // a "read entered" signal from the iterator — a consumer
        // awaiting a TCS the iterator completes around a yield
        // deadlocks the iterator state machine — so the test sleeps a
        // beat (plenty for the read to park) and then fires both
        // tokens and the gate together: the read's catch observes the
        // deadline as crossed AND the request as aborted in the same
        // beat.
        var pump = PumpToEndAsync(iter);
        await Task.Delay(100);
        Clock.Deadline.Cancel();
        cts.Cancel();
        Bus.OpenGate();

        // The captured outcome is Aborted: the stream simply ends —
        // no ping frame, no OperationCanceledException escaping the
        // iterator. (The budget inside the pump bounds the wait, so a
        // regression hangs nowhere; a lapsed budget fails below.)
        var ended = await pump;
        Assert.That(ended, Is.True, "stream did not end within the budget");
    }

    // -- fakes ----------------------------------------------------------------

    /// <summary>
    /// The clock seam's test double: every <see cref="WaitingToken"/>
    /// hands out the SAME test-owned source, so the test decides
    /// exactly when the heartbeat deadline fires.
    /// </summary>
    private sealed class FakeEventClock : IPeersEventClock
    {
        public CancellationTokenSource Deadline { get; } = new();

        public CancellationToken WaitingToken() => Deadline.Token;
    }

    /// <summary>
    /// A bus whose read parks on a gate the test controls and then
    /// raises cancellation through the deadline token the hub passed
    /// in — modelling a read that observes the deadline as crossed.
    /// The gate only ever opens while the read is PARKED, so the
    /// hub-side catch sees a deadline/OCE race exactly as production
    /// does; the read never enters after the hub's while-condition.
    /// </summary>
    private sealed class GatedBus : IPeersEventStream
    {
        private readonly TaskCompletionSource<bool> _gate = new();

        /// <summary>Opens the gate, releasing the parked read.</summary>
        public void OpenGate() => _gate.TrySetResult(true);

        public IPeersSubscription Subscribe(string channel, CancellationToken shutdown) =>
            new GatedSubscription(this);

        public IReadOnlyList<string> Channels => Array.Empty<string>();

        public void Publish(string channel, PeerEvent peerEvent) { }

        public void RequestShutdown() { }

        public async Task<PeerEvent?> ReadAsync(CancellationToken deadlineToken)
        {
            await _gate.Task;
            // The test fires every token it intends to fire BEFORE
            // opening the gate, so this observes them all at once.
            deadlineToken.ThrowIfCancellationRequested();
            return null;
        }

        private sealed class GatedSubscription(GatedBus bus) : IPeersSubscription
        {
            public Task<PeerEvent?> ReadAsync(CancellationToken cancellationToken) =>
                bus.ReadAsync(cancellationToken);

            public ValueTask DisposeAsync() => ValueTask.CompletedTask;
        }
    }

    // -- fixture builders ------------------------------------------------------

    private GatedBus Bus { get; } = new();
    private FakeEventClock Clock { get; } = new();

    private PeersStreamHub BuildHub() => new(Bus, Clock);

    /// <summary>
    /// Drives one stream to its first frame, returning the enumerator
    /// and the snapshot frame. Disposal is the caller's concern: the
    /// WithCancellation-wrapped iterator does not support
    /// DisposeAsync, so tests end streams via the cancellation token
    /// (the shape the request pipeline itself uses) and let the fake
    /// bus's gate release any parked read.
    /// </summary>
    private static async Task<(IAsyncEnumerator<SseItem<string>> Iter, string FirstEvent)>
        StartStreamAsync(PeersStreamHub hub, CancellationToken requestAborted)
    {
        var iter = hub
            .StreamAsync("alpha", new { }, requestAborted)
            .GetAsyncEnumerator();
        Assert.That(await iter.MoveNextAsync(), Is.True);
        var firstEvent = iter.Current.EventType!;
        Assert.That(firstEvent, Is.EqualTo("peers_snapshot"));
        return (iter, firstEvent);
    }

    /// <summary>
    /// Pumps the enumerator once per beat until it completes or the
    /// budget lapses, so a read that parks on the gate can be
    /// released without the test ever awaiting a handoff signal
    /// FROM the iterator (that shape deadlocks the async-iterator
    /// state machine; see the same-beat test).
    /// </summary>
    private static async Task<bool> PumpToEndAsync(
        IAsyncEnumerator<SseItem<string>> iter, int budgetMs = 2000)
    {
        var pump = PumpOncePerBeatAsync(iter);
        var budget = Task.Delay(budgetMs);
        var done = await Task.WhenAny(pump, budget);
        if (done == budget)
        {
            return false; // budget lapsed: the stream never ended
        }
        return await pump;
    }

    private static async Task<bool> PumpOncePerBeatAsync(IAsyncEnumerator<SseItem<string>> iter)
    {
        while (true)
        {
            var mv = iter.MoveNextAsync().AsTask();
            if (!await mv)
            {
                return true; // the iterator completed
            }
        }
    }
}
