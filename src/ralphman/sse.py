"""Server-Sent Events machinery.

Section extracted from ``server.py``: the shutdown
flag, the heartbeat interval, and the ``_serve_sse`` handler body plus
channel validation. The handler methods stay on ``RalphManHandler`` and
delegate here; the card-event poller lives in ``board_api``.
"""

from __future__ import annotations

import json
import queue
import threading
from urllib.parse import unquote, urlparse

import ralphman.board_api as board_api
import ralphman.chat_api as chat_api
import ralphman.events as event_bus_module
import ralphman.log_exporter as log_exporter
import ralphman.paths as paths
from ralphman.events_log import constants as events_log_constants
from ralphman.health import bridge as health_bridge
from ralphman.chats import ChatNotFoundError
from ralphman.shared.clock import RealClock

# SSE stream settings: heartbeat interval and the queue pull timeout.
SSE_HEARTBEAT_SECONDS = 15.0
# Set by processes.shutdown_all() so held-open SSE handlers exit promptly.
sse_shutdown = threading.Event()


def serve_sse(handler) -> None:
    """Stream events over Server-Sent Events (``RalphManHandler._serve_sse``).

    ``GET /api/events?chatId=<id>`` subscribes to a single chat.
    ``GET /api/events?channel=<name>`` subscribes to a board-scoped
    channel: ``board`` (card create/move/delete and scheduler status
    changes), ``card-<id>`` (new event rows for that card's goal
    DB, published by the server-side poll-and-publish thread - see
    :func:`board_api._ensure_card_poller`), ``feature-<id>`` (the
    feature's status-transition events), or ``chats``
    (chat-list-level events such as ``chat_reordered``), ``health``
    (``health_updated`` signals from the health bus bridge), or ``events``
    (lightweight ``queue_event`` / ``dead_letter_event`` notify signals
    from the durable event log — the client refetches the paged
    events endpoints on receipt), or ``runs`` (``runs_updated`` notifies
    from the log exporter after a flush appends new events to the
    ``.ralph`` tree — the client refetches the runs list on receipt).
    ``card-<id>`` and ``feature-<id>`` connections also carry the board
    base layer merged into the same stream: each board event is wrapped
    as ``{"channel": "board", "type": ..., "data": ...}`` so the client
    can tell which logical channel it came from. Chat connections have
    no base layer (no board bleed). Either way
    the handler writes
    ``event:``/``data:`` frames until the client disconnects (write
    failure), the shutdown flag is set, or the subscriber's queue is
    dropped (client too slow). A ``: ping`` comment is sent every
    :data:`SSE_HEARTBEAT_SECONDS` so idle connections stay alive and
    dead ones are noticed.
    """
    parsed = urlparse(handler.path)
    params = {}
    for pair in parsed.query.split("&"):
        if "=" in pair:
            key, value = pair.split("=", 1)
            params[key] = unquote(value)
    chat_id = params.get("chatId", "")
    channel = params.get("channel", "")
    if not chat_id and not channel:
        return handler._send_error_json(
            "chatId or channel is required.", 400)
    if chat_id and channel:
        return handler._send_error_json(
            "Provide either chatId or channel, not both.", 400)
    if channel:
        if not validate_sse_channel(handler, channel):
            return
    else:
        try:
            paths.get_chat_store().get_chat(chat_id)
        except ChatNotFoundError as exc:
            return handler._send_error_json(str(exc), 404)
        except ValueError as exc:
            return handler._send_error_json(str(exc), 400)

    handler.send_response(200)
    handler.send_header("Content-Type", "text/event-stream; charset=utf-8")
    handler.send_header("Cache-Control", "no-cache")
    handler.send_header("Connection", "close")
    handler.end_headers()
    handler.close_connection = True

    bus = event_bus_module.bus
    # ``overlay`` is the channel named in the query string; ``base`` is an
    # additional always-on channel merged into the same stream. The board
    # base layer is multiplexed onto ``card-<id>`` and ``feature-<id>``
    # connections (board-view SSE): the overlay carries the card's event
    # rows / the feature's transition events, the base carries
    # board-channel events (card_moved, scheduler_status).
    # Chat connections (``chatId=...``) have no base: no board bleed.
    overlay = None
    base = None
    if channel:
        if channel.startswith(board_api.CARD_CHANNEL_PREFIX):
            overlay = board_api._subscribe_card_channel(
                channel[len(board_api.CARD_CHANNEL_PREFIX):])
            base = bus.subscribe(board_api.BOARD_CHANNEL)
        elif channel.startswith(board_api.FEATURE_CHANNEL_PREFIX):
            overlay = bus.subscribe(channel)
            base = bus.subscribe(board_api.BOARD_CHANNEL)
        else:
            # ``board`` and ``chats`` are plain single-channel subscriptions.
            overlay = bus.subscribe(channel)
    else:
        overlay = bus.subscribe(chat_id)
    queues = [(overlay, False)]
    if base is not None:
        queues.append((base, True))
    try:
        while not sse_shutdown.is_set():
            pulled = _pull_event(queues)
            if pulled is None:
                handler.wfile.write(b": ping\n\n")
                handler.wfile.flush()
                continue
            event, wrapped = pulled
            if wrapped:
                # Board base layer: the bus event's payload is already the
                # ``{type, data}`` envelope (the ``scheduler_status``
                # convention); re-wrap it so the client
                # can tell which logical channel the event came from.
                payload = {"channel": board_api.BOARD_CHANNEL,
                           "type": event["type"],
                           "data": event["payload"]}
            else:
                payload = event["payload"]
            frame = "event: %s\ndata: %s\n\n" % (
                event["type"], json.dumps(payload))
            handler.wfile.write(frame.encode("utf-8"))
            handler.wfile.flush()
    except (BrokenPipeError, ConnectionResetError, OSError):
        pass  # client is gone; just unsubscribe and exit
    finally:
        if channel:
            if overlay is not None and base is not None:
                # card-/feature-<id>: overlay + board base.
                if channel.startswith(board_api.CARD_CHANNEL_PREFIX):
                    board_api._unsubscribe_card_channel(
                        channel[len(board_api.CARD_CHANNEL_PREFIX):], overlay)
                else:
                    bus.unsubscribe(channel, overlay)
                bus.unsubscribe(board_api.BOARD_CHANNEL, base)
            elif overlay is not None:
                bus.unsubscribe(channel, overlay)
        else:
            bus.unsubscribe(chat_id, overlay)


#: Module-level singleton so the parameter default is not a per-call
#: function invocation (bugbear B008); callers can still inject a clock.
_DEFAULT_CLOCK = RealClock()


def _pull_event(queues, clock=_DEFAULT_CLOCK):
    """Block until one of ``queues`` has an event.

    ``queues`` is a list of ``(queue, wrapped)`` pairs where ``wrapped``
    marks the board base-layer queue. Returns ``(event, wrapped)`` for the
    first queue with a pending event, or ``None`` after
    :data:`SSE_HEARTBEAT_SECONDS` of silence so the caller can send a
    ``: ping`` heartbeat. ``queue.Queue`` is backed by a condition
    variable rather than a file descriptor, so the queues are polled with
    a short sleep instead of ``select``. ``clock`` (a
    :class:`~shared.clock.Clock`, default ``RealClock``) is the timing
    seam: ``clock.monotonic()`` and ``clock.sleep()`` replace the
    direct ``time`` calls so tests can inject a fake clock.
    """
    deadline = clock.monotonic() + SSE_HEARTBEAT_SECONDS
    while not sse_shutdown.is_set():
        for q, wrapped in queues:
            try:
                return q.get_nowait(), wrapped
            except queue.Empty:
                continue
        remaining = deadline - clock.monotonic()
        if remaining <= 0:
            return None
        clock.sleep(min(remaining, 0.05))
    return None


def validate_sse_channel(handler, channel: str) -> bool:
    """Validate a board-scoped SSE channel name; 400/404 on failure.

    Returns True when the channel is valid. ``board`` and ``chats``
    are always valid; ``card-<id>`` requires the card to exist
    and ``feature-<id>`` the feature to exist (404 otherwise).
    """
    if channel == board_api.BOARD_CHANNEL:
        return True
    if channel == chat_api.CHATS_CHANNEL:
        return True
    if channel == health_bridge.HEALTH_CHANNEL:
        return True
    if channel == events_log_constants.EVENTS_CHANNEL:
        return True
    if channel == log_exporter.RUNS_CHANNEL:
        return True
    if channel.startswith(board_api.CARD_CHANNEL_PREFIX):
        card_id = channel[len(board_api.CARD_CHANNEL_PREFIX):]
        try:
            board_api.validate_card_id(card_id)
            paths.get_board_store().get_card(card_id)
            return True
        except ValueError:
            handler._send_error_json("Card not found: %s" % card_id, 404)
        except board_api.board_module.CardNotFoundError:
            handler._send_error_json("Card not found: %s" % card_id, 404)
        return False
    if channel.startswith(board_api.FEATURE_CHANNEL_PREFIX):
        feature_id = channel[len(board_api.FEATURE_CHANNEL_PREFIX):]
        try:
            board_api.validate_feature_id(feature_id)
            paths.get_board_store().get_feature(feature_id)
            return True
        except ValueError:
            handler._send_error_json("Feature not found: %s" % feature_id, 404)
        except board_api.board_module.FeatureNotFoundError:
            handler._send_error_json("Feature not found: %s" % feature_id, 404)
        return False
    handler._send_error_json(
        "Invalid channel: %r (allowed: board, chats, health, events, "
        "card-<id>, feature-<id>)" % channel, 400)
    return False
