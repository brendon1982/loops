#!/usr/bin/env python3
"""The control plane's cross-origin back-channel: peers + peers SSE.

A workspace page holding a valid registry entry id can (1) read the
other registry entries through ``GET /api/workspaces/<id>/peers`` and
(2) follow changes through the SSE stream ``GET /api/workspaces/<id>/events``.
Both routes answer any origin: registry ids are uuid4 and are treated as
non-secret capabilities, and the desktop loopback threat model makes
``*`` acceptable for these id-scoped read routes — the same rationale
as the control plane's identity GET.

The stream sends the current full peers snapshot as its first event
(``peers_snapshot``) and a ``peers_updated`` event carrying a fresh
FULL snapshot (replace-wholesale semantics, never diffs) whenever the
registry changes. The bus is in-memory only — these payloads are NOT
durable event-log rows.

Deliberately small and stdlib-only: the bus comes from the standalone
:mod:`events` module; the frame/heartbeat conventions mirror the
workspace server's SSE machinery (:mod:`sse`), written fresh — the
control plane imports nothing from the board/chat stack.
"""

from __future__ import annotations

import json
import logging
import os
import queue
import sys
import threading

try:
    from shared.clock import RealClock
except ImportError:  # running with ralphman/ itself on sys.path (server)
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from shared.clock import RealClock

logger = logging.getLogger(__name__)

try:
    from ralphman.events import EventBus
except ImportError:  # running with ralphman/ itself on sys.path (server)
    from events import EventBus

#: The process-wide peers bus: one channel per workspace id, subscriber
#: queues per SSE connection. In-memory only — never durable rows.
bus = EventBus()

#: Set by the control plane's shutdown path so held-open stream
#: handlers exit promptly instead of waiting out the heartbeat.
peers_shutdown = threading.Event()

#: Heartbeat interval of the stream (seconds): a ``: ping`` comment
#: frame after this much silence keeps the connection and intermediaries
#: honest, same convention as the workspace server's SSE stream.
PEERS_HEARTBEAT_SECONDS = 15.0


def request_shutdown() -> None:
    """Ask every open stream to exit; safe to call more than once."""
    peers_shutdown.set()


def publish_peers_updated(snapshot_for) -> None:
    """Broadcast a FULL peers snapshot to every open stream.

    ``snapshot_for(workspace_id)`` returns the peer list for one
    subscriber (the caller is excluded from its own peers), and is
    invoked once per live channel — only ids with an open stream are
    asked to build a snapshot. A subscriber that fails to receive is
    skipped, never fatal.
    """
    for workspace_id in bus.channels():
        try:
            bus.publish(workspace_id, "peers_updated",
                        {"peers": snapshot_for(workspace_id)})
        except Exception:  # noqa: BLE001 - one bad publish never breaks the rest
            logger.debug("peers_updated publish for %s failed",
                         workspace_id, exc_info=True)


def _write_frame(wfile, event_type: str, payload: dict) -> None:
    """Write one ``event:``/``data:`` SSE frame and flush it."""
    frame = "event: %s\ndata: %s\n\n" % (event_type, json.dumps(payload))
    wfile.write(frame.encode("utf-8"))
    wfile.flush()


def _pull_event(q, clock=None):
    """Block until the subscriber queue has an event or the deadline hits.

    Returns the queued event, or ``None`` after
    :data:`PEERS_HEARTBEAT_SECONDS` of silence (the caller sends the
    heartbeat) or once shutdown is requested. ``clock`` is the timing
    seam (``shared.clock``); ``queue.Queue`` is polled with a short
    sleep instead of ``select``.
    """
    clock = clock or _DEFAULT_CLOCK
    deadline = clock.monotonic() + PEERS_HEARTBEAT_SECONDS
    while not peers_shutdown.is_set():
        try:
            return q.get_nowait()
        except queue.Empty:
            pass
        remaining = deadline - clock.monotonic()
        if remaining <= 0:
            return None
        clock.sleep(min(remaining, 0.05))
    return None


#: Module-level singleton so the parameter default is not a per-call
#: function invocation (bugbear B008); callers can still inject a clock.
_DEFAULT_CLOCK = RealClock()


def serve_peers_events(handler, workspace_id: str, snapshot_for,
                       clock=None) -> None:
    """Stream one workspace's peers events (SSE) until it ends.

    Writes the response headers (plus the cross-origin ``*`` header —
    this route answers any origin), sends the current full peers
    snapshot as the first event, then forwards ``peers_updated`` frames
    with ``: ping`` heartbeats. Subscribes BEFORE the first snapshot is
    written so an update cannot slip between snapshot and subscription;
    a subscriber that briefly sees a duplicate snapshot is harmless —
    frames are replace-wholesale. Exits on client disconnect, on
    :func:`request_shutdown`, or on a write failure.
    """
    q = bus.subscribe(workspace_id)
    handler.send_response(200)
    handler.send_header("Content-Type", "text/event-stream; charset=utf-8")
    handler.send_header("Cache-Control", "no-cache")
    handler.send_header("Connection", "close")
    # This route is cross-origin readable, like the peers GET (see the
    # module docstring); the base handler's header list is untouched.
    handler.send_header("Access-Control-Allow-Origin", "*")
    handler.end_headers()
    handler.close_connection = True
    try:
        _write_frame(handler.wfile, "peers_snapshot",
                     {"peers": snapshot_for(workspace_id)})
        while not peers_shutdown.is_set():
            event = _pull_event(q, clock)
            if event is None:
                handler.wfile.write(b": ping\n\n")
                handler.wfile.flush()
                continue
            _write_frame(handler.wfile, event["type"], event["payload"])
    except (BrokenPipeError, ConnectionResetError, OSError):
        # The client is gone; just unsubscribe and exit.
        logger.debug("peers stream for %s ended with the client",
                     workspace_id, exc_info=True)
    finally:
        bus.unsubscribe(workspace_id, q)
