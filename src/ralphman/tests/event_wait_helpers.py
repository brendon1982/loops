#!/usr/bin/env python3
"""Event-backed wait helpers for the test suite.

When a test's wait is effectively "an event was published on a
channel/topic", waiting should be a blocking read on the subscribed
queue (``queue.get(timeout=...)``) rather than a poll-until-timeout
loop over an indirect observation (a wfile's buffered bytes, a
``subscriber_count`` spin). These helpers convert the standard
publish -> queue -> get pattern into a single bounded blocking read:

* :func:`subscribe_with_queue` registers the bus subscription *and*
  returns the queue in one call, so a test can block on events from
  the instant it attaches its client — the subscribe-time race (a
  publish landing between client start and subscription) disappears.
* :func:`collect_events_until` blocks for up to ``timeout`` but
  returns as soon as ``expected`` events have arrived (or the queue
  stays quiet for the settle window when no count is known).

Only event-correlated waits belong here. Predicate waits with no
backing published event (e.g. "the card's column became failed" with
no event emitted) must stay as poll loops — see ``waiting.py``.
"""

from __future__ import annotations

import queue
import time

# Shared test bootstrap: the sanctioned path setup.
from ralphman.testing import bootstrap  # noqa: F401
import ralphman.events as event_bus_module
events = event_bus_module  # noqa: F811

#: How long a quiet queue must stay quiet before collection ends. The
#: window only skips *waiting* — anything already in the queue is
#: drained first, so no observable event is dropped.
SETTLE_SECONDS = 0.1


def subscribe_with_queue(channel: str, cleanup) -> queue.Queue:
    """Subscribe to ``channel`` on the bus, registering cleanup.

    ``cleanup`` is the owner's teardown hook (e.g. ``addCleanup``),
    called as ``cleanup(bus.unsubscribe, channel, queue_)``. Returns
    the subscriber queue so the caller can block on published events
    immediately — no polling window between subscribe and use.
    """
    queue_ = event_bus_module.bus.subscribe(channel)
    cleanup(event_bus_module.bus.unsubscribe, channel, queue_)
    return queue_


def _get_nowait(queue_):
    try:
        return queue_.get_nowait()
    except queue.Empty:
        return None


def wait_for_frames(wfile, tags, timeout: float = 5.0,
                    poll: float = 0.02) -> bool:
    """Wait until every byte tag has been written to ``wfile``.

    A bus queue read can complete before the SSE handler thread has
    pulled the event and written its frame, so an assertion on the
    stream's bytes still needs this (short) wait-for-write. The
    *event* wait itself is the blocking queue read; this only covers
    the handler's write latency.
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        data = wfile.getvalue()
        if all(tag in data for tag in tags):
            return True
        time.sleep(poll)
    return False


def collect_events_until(queue_, timeout: float = 5.0,
                         expected: int = None) -> list:
    """Blocking read of published events from ``queue_``.

    With ``expected`` set, each event is a blocking ``get`` with a
    timeout that shortens as the deadline approaches; the read
    returns as soon as ``expected`` events have arrived. Without a
    count, events are read blocking until the queue stays quiet for
    ``SETTLE_SECONDS`` (then drained one last time). Both forms
    respect ``timeout`` as an overall deadline.
    """
    events = []
    deadline = time.monotonic() + timeout
    if expected is not None:
        while len(events) < expected:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            try:
                events.append(queue_.get(timeout=remaining))
            except queue.Empty:
                break
        # Drain anything else that arrived alongside the expected set.
        while True:
            event = _get_nowait(queue_)
            if event is None:
                break
            events.append(event)
        return events
    quiet_since = time.monotonic()
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        try:
            events.append(queue_.get(timeout=min(remaining, SETTLE_SECONDS)))
            quiet_since = time.monotonic()
        except queue.Empty:
            if time.monotonic() - quiet_since >= SETTLE_SECONDS:
                break
    while True:
        event = _get_nowait(queue_)
        if event is None:
            break
        events.append(event)
    return events
