"""HTTP route bodies for the ``/api/chats`` endpoints.

Extracted from ``chat_api.py`` to keep that module under the file-size
guardrail. The handlers are thin: they parse the request, call the
``chat_api`` helpers, and map exceptions to status codes. All chat
logic (store access, message send, turn management) stays in
``chat_api``.
"""

from __future__ import annotations

import json
from urllib.parse import unquote

import chat_api
import paths
from chats import ChatNotFoundError


def handle_chats_get(handler, path: str, parsed) -> None:
    """Serve GET /api/chats and /api/chats/<id>."""
    if path == "/api/chats":
        return handler._send_json({"chats": chat_api.list_chats()})
    if path.startswith("/api/chats/"):
        chat_id = unquote(path[len("/api/chats/"):])
        try:
            return handler._send_json(chat_api.get_chat(chat_id))
        except ChatNotFoundError as exc:
            return handler._send_error_json(str(exc), 404)
        except ValueError as exc:
            return handler._send_error_json(str(exc), 400)


def handle_chats_post(handler, path: str, parsed) -> None:
    """Serve POST /api/chats, .../messages, .../stop, .../cancel-watch
    and .../position."""
    if path == "/api/chats":
        try:
            body = json.loads(handler._read_body() or b"{}")
            title = body.get("title", "")
            if not isinstance(title, str):
                raise ValueError("Title must be a string.")
            return handler._send_json(chat_api.create_chat(title), 201)
        except ValueError as exc:
            return handler._send_error_json(str(exc), 400)
    if path.startswith("/api/chats/") and path.endswith("/messages"):
        chat_id = unquote(path[len("/api/chats/"):-len("/messages")])
        try:
            body = json.loads(handler._read_body() or b"{}")
            text = body.get("text", "")
            if not isinstance(text, str):
                raise ValueError("Message must be a string.")
            chat = chat_api.send_chat_message(chat_id, text)
            return handler._send_json(chat, 202)
        except ChatNotFoundError as exc:
            return handler._send_error_json(str(exc), 404)
        except chat_api.TurnBusyError as exc:
            return handler._send_error_json(str(exc), 409)
        except ValueError as exc:
            return handler._send_error_json(str(exc), 400)
    if path.startswith("/api/chats/") and path.endswith("/stop"):
        chat_id = unquote(path[len("/api/chats/"):-len("/stop")])
        try:
            paths.get_chat_store().get_chat(chat_id)
        except ChatNotFoundError as exc:
            return handler._send_error_json(str(exc), 404)
        except ValueError as exc:
            return handler._send_error_json(str(exc), 400)
        # Goal 19: stop is chat-level — the helper returns True
        # whenever the chat is in a stoppable state (turn running, a
        # watch pending, or the stop flag already set), not only while
        # a turn is running.
        if chat_api.stop_chat_turn(chat_id):
            return handler._send_json({"ok": True, "stopping": True})
        return handler._send_error_json(
            "This chat is not in a stoppable state.", 409)
    if path.startswith("/api/chats/") and path.endswith("/cancel-watch"):
        chat_id = unquote(
            path[len("/api/chats/"):-len("/cancel-watch")])
        try:
            chat = chat_api.cancel_watch(chat_id)
            return handler._send_json(chat)
        except ChatNotFoundError as exc:
            return handler._send_error_json(str(exc), 404)
        except ValueError as exc:
            # No watch is pending: the wait cannot be cancelled.
            return handler._send_error_json(str(exc), 409)
    if path.startswith("/api/chats/") and path.endswith("/position"):
        chat_id = unquote(path[len("/api/chats/"):-len("/position")])
        try:
            body = json.loads(handler._read_body() or b"{}")
            chat = chat_api.reorder_chat(chat_id, body.get("position"))
            return handler._send_json(chat)
        except ChatNotFoundError as exc:
            return handler._send_error_json(str(exc), 404)
        except ValueError as exc:
            return handler._send_error_json(str(exc), 400)


def handle_chats_delete(handler, path: str, parsed) -> None:
    """Serve DELETE /api/chats/<id>."""
    chat_id = unquote(path[len("/api/chats/"):])
    try:
        chat_api.delete_chat(chat_id)
        return handler._send_json({"ok": True})
    except ChatNotFoundError as exc:
        return handler._send_error_json(str(exc), 404)
    except chat_api.TurnBusyError as exc:
        return handler._send_error_json(str(exc), 409)
    except OSError as exc:
        return handler._send_error_json(str(exc), 500)
