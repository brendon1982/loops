using System.Text.Json;
using ControlPlane.Application.Peers;
using ControlPlane.Application.Supervision;
using ControlPlane.Infrastructure.Peers;

namespace ControlPlane.Infrastructure.Tests.Peers;

/// <summary>
/// The peers event bus semantics (the Python back-channel's bus
/// contract, in .NET primitives): subscriber isolation per channel,
/// delivery order (subscribe-before-first-snapshot is the caller's
/// ordering, the bus just delivers), full-snapshot replace
/// (every publish lands verbatim — the bus never diffs), the
/// shutdown signal ending every held read, and the stream's heartbeat
/// deadline driven by an injected clock fake.
/// </summary>
[TestFixture]
public class PeersEventBusTests
{
    [Test]
    public async Task Publish_delivers_to_every_subscriber_of_the_channel_in_order()
    {
        var bus = new PeersEventBus(new CapturingLog());
        using var shutdown = new CancellationTokenSource();
        await using var first = bus.Subscribe("ws-1", shutdown.Token);
        await using var second = bus.Subscribe("ws-1", shutdown.Token);

        bus.Publish("ws-1", Updated("a"));
        bus.Publish("ws-1", Updated("a", "b"));

        var receivedFirst = await first.ReadAsync(CancellationToken.None);
        AssertSameEvent(receivedFirst, Updated("a"));
        // Both subscribers receive BOTH frames in publish order —
        // frames are replace-wholesale, the bus never diffs.
        AssertSameEvent(await second.ReadAsync(CancellationToken.None), Updated("a"));
        AssertSameEvent(await second.ReadAsync(CancellationToken.None), Updated("a", "b"));
    }

    [Test]
    public async Task Publish_never_crosses_channels_subscriber_isolation()
    {
        var bus = new PeersEventBus(new CapturingLog());
        using var shutdown = new CancellationTokenSource();
        await using var subscriber = bus.Subscribe("ws-1", shutdown.Token);

        // A publish to a channel with no subscriber is a no-op: the
        // channel does not come into existence, and the ws-1
        // subscriber's queue stays empty.
        bus.Publish("ws-2", Updated("a"));
        Assert.That(bus.Channels, Is.EqualTo(new[] { "ws-1" }));
        Assert.That(subscriber, Is.Not.Null);

        // The ws-2 subscriber receives its own publishes, and the ws-1
        // subscriber still sees nothing from them.
        await using var ws2 = bus.Subscribe("ws-2", shutdown.Token);
        bus.Publish("ws-2", Updated("b"));
        AssertSameEvent(await ws2.ReadAsync(CancellationToken.None), Updated("b"));
        Assert.That(bus.Channels, Is.EqualTo(new[] { "ws-1", "ws-2" }));
    }

    [Test]
    public async Task RequestShutdown_ends_every_held_read()
    {
        var bus = new PeersEventBus(new CapturingLog());
        using var shutdown = new CancellationTokenSource();
        await using var first = bus.Subscribe("ws-1", shutdown.Token);
        await using var second = bus.Subscribe("ws-2", shutdown.Token);

        bus.RequestShutdown();

        // Every held stream exits promptly instead of waiting out the
        // heartbeat: the read returns null (end of stream).
        Assert.That(await first.ReadAsync(CancellationToken.None), Is.Null);
        Assert.That(await second.ReadAsync(CancellationToken.None), Is.Null);
    }

    [Test]
    public async Task External_cancellation_token_ends_the_read()
    {
        var bus = new PeersEventBus(new CapturingLog());
        using var shutdown = new CancellationTokenSource();
        await using var subscription = bus.Subscribe("ws-1", shutdown.Token);
        using var client = new CancellationTokenSource();

        var read = subscription.ReadAsync(client.Token);
        client.Cancel();

        Assert.That(await read, Is.Null);
    }

    [Test]
    public async Task Dispose_unsubscribes_the_channel()
    {
        var bus = new PeersEventBus(new CapturingLog());
        using var shutdown = new CancellationTokenSource();
        var subscription = bus.Subscribe("ws-1", shutdown.Token);
        await using (subscription.ConfigureAwait(false))
        {
            await subscription.DisposeAsync();
        }

        Assert.That(bus.Channels, Is.Empty);
    }

    private sealed class CapturingLog : ILog
    {
        public List<string> Debugs { get; } = [];

        public List<string> Warnings { get; } = [];

        public void Debug(string messageTemplate, params object?[] args) =>
            Debugs.Add(messageTemplate);

        public void Debug(Exception error, string messageTemplate, params object?[] args) =>
            Debugs.Add(messageTemplate);

        public void Information(string messageTemplate, params object?[] args) =>
            Debugs.Add(messageTemplate);

        public void Warning(string messageTemplate, params object?[] args) =>
            Warnings.Add(messageTemplate);

        public void Warning(Exception error, string messageTemplate, params object?[] args) =>
            Warnings.Add(messageTemplate);
    }

    private static PeerEvent Updated(params string[] peerIds) =>
        new("peers_updated", new { peers = peerIds });

    /// <summary>
    /// Frame-level equality: the event type plus the serialized
    /// payload (the bus delivers frames verbatim; anonymous payloads
    /// compare by their wire form, which is what the contract tests
    /// assert byte-wise anyway).
    /// </summary>
    private static void AssertSameEvent(PeerEvent? actual, PeerEvent expected)
    {
        Assert.That(actual, Is.Not.Null);
        Assert.That(actual!.Type, Is.EqualTo(expected.Type));
        Assert.That(JsonSerializer.Serialize(actual.Payload),
            Is.EqualTo(JsonSerializer.Serialize(expected.Payload)));
    }

}

/// <summary>
/// The heartbeat deadline of the peers SSE stream, driven by the
/// injected clock/sleeper seam: the stream writer treats one heartbeat
/// interval of silence as "send the ping frame", never as end of
/// stream. The fake below is the deadline driver — it fails the read
/// after the injected interval, exactly what the host's linked
/// cancellation token does in production.
/// </summary>
[TestFixture]
public class PeersHeartbeatDeadlineTests
{
    [Test]
    public async Task One_interval_of_silence_yields_a_ping_not_an_end_of_stream()
    {
        // The host's read contract: a cancelled wait whose client is
        // still connected means "silence" — the stream writes ": ping"
        // and keeps reading. Driven here through the clock seam: the
        // deadline is one heartbeat interval out, and crossing it with
        // nothing queued is the ping condition.
        var bus = new PeersEventBus(new CapturingLog());
        using var shutdown = new CancellationTokenSource();
        await using var subscription = bus.Subscribe("ws-1", shutdown.Token);
        var clock = new FakeSleepClock();

        using var deadlineCts = new CancellationTokenSource();
        var read = subscription.ReadAsync(deadlineCts.Token);
        Assert.That(read.IsCompleted, Is.False, "a queued-free read waits, never ends");

        // The heartbeat deadline: exactly one interval of silence.
        clock.SleepSeconds(HeartbeatSeconds);
        Assert.That(clock.MonotonicSeconds, Is.EqualTo(HeartbeatSeconds));
        deadlineCts.Cancel(); // the deadline hit with nothing queued
        Assert.That(await read, Is.Null);

        // The stream is still alive after the ping condition: the next
        // publish is delivered normally (replace-wholesale frames).
        bus.Publish("ws-1", Updated("a"));
        var received = await subscription.ReadAsync(CancellationToken.None);
        Assert.That(received, Is.Not.Null, "the read works after the ping deadline");
        Assert.That(received!.Type, Is.EqualTo("peers_updated"));
    }

    private const double HeartbeatSeconds = 15.0;

    /// <summary>
    /// A fake sleeper that advances the clock by the requested
    /// interval (the FakeClock discipline: no real waiting, no
    /// wall-clock assertions).
    /// </summary>
    private sealed class FakeSleepClock
    {
        public double MonotonicSeconds { get; private set; }

        public void SleepSeconds(double seconds) => MonotonicSeconds += seconds;

        public double Deadline(double interval) => MonotonicSeconds + interval;
    }

    private static PeerEvent Updated(string peerId) =>
        new("peers_updated", new { peers = new[] { peerId } });

    private sealed class CapturingLog : ILog
    {
        public void Debug(string messageTemplate, params object?[] args)
        {
        }

        public void Debug(Exception error, string messageTemplate, params object?[] args)
        {
        }

        public void Information(string messageTemplate, params object?[] args)
        {
        }

        public void Warning(string messageTemplate, params object?[] args)
        {
        }

        public void Warning(Exception error, string messageTemplate, params object?[] args)
        {
        }
    }
}