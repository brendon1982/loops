using System.Threading.Channels;
using ControlPlane.Application.Supervision;

namespace ControlPlane.Application.Peers;

/// <summary>
/// The in-memory peers bus (the C# twin of the Python
/// <c>registry/backchannel.py</c> bus): one channel per workspace id,
/// one subscriber queue per SSE connection, in-memory only — these
/// payloads are never durable event-log rows.
///
/// The Python shape (a queue per subscriber behind one lock, polling
/// with short sleeps) is deliberately NOT ported literally: .NET gets
/// a <see cref="Channel{T}"/> per subscriber (unbounded, matching the
/// Python queue's unboundedness — the Python peers bus passes no
/// maxsize), awaited with cancellation tokens. A broadcast asks
/// <c>snapshotFor</c> once per live channel; a subscriber that fails
/// to receive is skipped, never fatal.
/// </summary>
public sealed class PeersEventBus : IPeersEventStream
{
    private readonly object _lock = new();
    private readonly Dictionary<string, List<Subscription>> _subscribers = new();
    private readonly ILog _log;

    public PeersEventBus(ILog log) => _log = log;

    /// <inheritdoc />
    public IPeersSubscription Subscribe(string channel, CancellationToken shutdown)
    {
        var subscription = new Subscription(shutdown);
        lock (_lock)
        {
            if (!_subscribers.TryGetValue(channel, out var list))
            {
                list = new List<Subscription>();
            }

            list.Add(subscription);
            _subscribers[channel] = list;
            subscription.Disposed += () => Remove(channel, subscription);
        }

        return subscription;
    }

    private void Remove(string channel, Subscription subscription)
    {
        lock (_lock)
        {
            if (!_subscribers.TryGetValue(channel, out var list))
            {
                return;
            }

            list.Remove(subscription);
            if (list.Count == 0)
            {
                // The last subscriber gone: the channel ceases to
                // exist (the Python bus deletes the empty queue list).
                _subscribers.Remove(channel);
            }
        }
    }

    /// <inheritdoc />
    public IReadOnlyList<string> Channels
    {
        get
        {
            lock (_lock)
            {
                return _subscribers
                    .Where(pair => pair.Value.Count > 0)
                    .Select(pair => pair.Key)
                    .ToList();
            }
        }
    }

    /// <inheritdoc />
    public void Publish(string channel, PeerEvent peerEvent)
    {
        Subscription[] targets;
        lock (_lock)
        {
            if (!_subscribers.TryGetValue(channel, out var list) || list.Count == 0)
            {
                return;
            }

            targets = list.ToArray();
        }

        foreach (var subscription in targets)
        {
            try
            {
                subscription.TryWrite(peerEvent);
            }
            catch (Exception exc)
            {
                // One bad subscriber never breaks the publish for the
                // rest (the Python bus's per-queue best effort).
                _log.Debug(exc, "Peers publish for channel '{WorkspaceId}' failed", channel);
            }
        }
    }

    /// <inheritdoc />
    public void RequestShutdown()
    {
        List<Subscription> all;
        lock (_lock)
        {
            all = _subscribers.SelectMany(pair => pair.Value).ToList();
        }

        foreach (var subscription in all)
        {
            subscription.RequestShutdown();
        }
    }

    private sealed class Subscription : IPeersSubscription
    {
        private readonly Channel<PeerEvent> _events =
            Channel.CreateUnbounded<PeerEvent>();
        private readonly CancellationTokenSource _shutdown;

        /// <summary>Invoked once when the subscription is disposed.</summary>
        public event Action? Disposed;

        private bool _disposed;

        public Subscription(CancellationToken externalShutdown)
        {
            _shutdown = CancellationTokenSource.CreateLinkedTokenSource(externalShutdown);
        }

        public void TryWrite(PeerEvent peerEvent) => _events.Writer.TryWrite(peerEvent);

        public void RequestShutdown() => _shutdown.Cancel();

        public async Task<PeerEvent?> ReadAsync(CancellationToken cancellationToken)
        {
            using var linked = CancellationTokenSource.CreateLinkedTokenSource(
                cancellationToken, _shutdown.Token);
            try
            {
                // Shutdown (external or bus-wide) cancels the wait: the
                // stream exits instead of waiting out the heartbeat.
                while (await _events.Reader.WaitToReadAsync(linked.Token))
                {
                    if (_events.Reader.TryRead(out var peerEvent))
                    {
                        return peerEvent;
                    }
                }

                return null;
            }
            catch (OperationCanceledException)
            {
                // Client disconnect or shutdown: end the read calmly;
                // the caller treats a null/abort as "stop streaming".
                return null;
            }
        }

        public ValueTask DisposeAsync()
        {
            if (!_disposed)
            {
                _disposed = true;
                _shutdown.Dispose();
                _events.Writer.TryComplete();
                Disposed?.Invoke();
            }

            return ValueTask.CompletedTask;
        }
    }
}