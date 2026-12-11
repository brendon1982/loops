"""Server-Sent Events machinery.

Section extracted from ``server.py`` (goal 11 refactor): the shutdown
flag, the heartbeat interval, and the ``_serve_sse`` handler body plus
channel validation. The handler methods stay on ``RalphManHandler`` and
delegate here; the card-event poller lives in ``board_api``.
"""

from __future__ import annotations

import json
import queue
import threading
from urllib.parse import unquote, urlparse

import board_api
import chat_api
import events as event_bus_module
import paths
from chats import ChatNotFoundError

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
    feature's pipeline run/step/proposal events, goal 16), or ``chats``
    (chat-list-level events such as ``chat_reordered``, goal 78). Either way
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
    if channel:
        if channel.startswith(board_api.CARD_CHANNEL_PREFIX):
            q = board_api._subscribe_card_channel(
                channel[len(board_api.CARD_CHANNEL_PREFIX):])
        else:
            # ``board``, ``card-<id>`` (handled above) and ``feature-<id>``
            # (goal 16) are all plain bus channels.
            q = bus.subscribe(channel)
    else:
        q = bus.subscribe(chat_id)
    try:
        while not sse_shutdown.is_set():
            try:
                event = q.get(timeout=SSE_HEARTBEAT_SECONDS)
            except queue.Empty:
                handler.wfile.write(b": ping\n\n")
                handler.wfile.flush()
                continue
            frame = "event: %s\ndata: %s\n\n" % (
                event["type"], json.dumps(event["payload"]))
            handler.wfile.write(frame.encode("utf-8"))
            handler.wfile.flush()
    except (BrokenPipeError, ConnectionResetError, OSError):
        pass  # client is gone; just unsubscribe and exit
    finally:
        if channel:
            if channel.startswith(board_api.CARD_CHANNEL_PREFIX):
                board_api._unsubscribe_card_channel(
                    channel[len(board_api.CARD_CHANNEL_PREFIX):], q)
            else:
                bus.unsubscribe(channel, q)
        else:
            bus.unsubscribe(chat_id, q)


def validate_sse_channel(handler, channel: str) -> bool:
    """Validate a board-scoped SSE channel name; 400/404 on failure.

    Returns True when the channel is valid. ``board`` and ``chats``
    (goal 78) are always valid; ``card-<id>`` requires the card to exist
    and ``feature-<id>`` the feature to exist (404 otherwise).
    """
    if channel == board_api.BOARD_CHANNEL:
        return True
    if channel == chat_api.CHATS_CHANNEL:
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
        "Invalid channel: %r (allowed: board, chats, card-<id>, "
        "feature-<id>)" % channel, 400)
    return False
