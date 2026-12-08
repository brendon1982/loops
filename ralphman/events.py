#!/usr/bin/env python3
"""Thread-safe pub/sub event bus for RalphMan's Server-Sent Events stream.

One global SSE stream (``GET /api/events``) multiplexes every chat: each
subscriber registers for a single chat id and receives that chat's events
through its own :class:`queue.Queue`. Publishing is non-blocking; a
subscriber whose queue overflows (a stalled or dead client) is dropped so
one slow consumer can never stall the server.

Stdlib only.
"""

from __future__ import annotations

import queue
import threading

# Maximum number of undelivered events per subscriber. When a subscriber
# falls this far behind it is removed instead of blocking the publisher.
MAX_QUEUE_SIZE = 256


class EventBus:
    """Per-chat subscriber queues guarded by a single lock."""

    def __init__(self, max_queue_size: int = MAX_QUEUE_SIZE):
        self._lock = threading.Lock()
        self._subscribers: dict[str, list[queue.Queue]] = {}
        self._max_queue_size = max_queue_size

    def subscribe(self, chat_id: str) -> queue.Queue:
        """Register a new subscriber for ``chat_id`` and return its queue."""
        q: queue.Queue = queue.Queue(maxsize=self._max_queue_size)
        with self._lock:
            self._subscribers.setdefault(chat_id, []).append(q)
        return q

    def unsubscribe(self, chat_id: str, q: queue.Queue) -> None:
        """Remove a subscriber's queue. Safe to call more than once."""
        with self._lock:
            subs = self._subscribers.get(chat_id)
            if not subs:
                return
            try:
                subs.remove(q)
            except ValueError:
                return
            if not subs:
                del self._subscribers[chat_id]

    def publish(self, chat_id: str, event_type: str, payload: dict) -> None:
        """Deliver one event to every subscriber of ``chat_id``.

        The payload is wrapped with the event type and the chat id so the
        SSE handler can write ``event:``/``data:`` frames. A subscriber
        whose queue is full is dropped (its client is too slow or gone).
        """
        event = {"chatId": chat_id, "type": event_type, "payload": payload}
        with self._lock:
            subs = list(self._subscribers.get(chat_id, ()))
        dead: list[queue.Queue] = []
        for q in subs:
            try:
                q.put_nowait(event)
            except queue.Full:
                dead.append(q)
        for q in dead:
            self.unsubscribe(chat_id, q)

    def subscriber_count(self, chat_id: str) -> int:
        """Number of active subscribers for a chat (0 if none)."""
        with self._lock:
            return len(self._subscribers.get(chat_id, ()))

    def channels(self) -> list[str]:
        """Channel names with at least one active subscriber."""
        with self._lock:
            return [name for name, subs in self._subscribers.items() if subs]


# The process-wide bus used by the server and the turn manager.
bus = EventBus()
