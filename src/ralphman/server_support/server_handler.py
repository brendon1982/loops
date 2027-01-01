#!/usr/bin/env python3
"""HTTP handler and server class for the RalphMan web UI.

Moved out of ``server.py`` so that module stays a thin entry point:
``server`` re-exports ``RalphManServer`` / ``RalphManHandler`` (plus the
loop-settings helpers defined here) and keeps ``main()`` and the
shutdown backstops. The handler itself is a pure router — every route
delegates to a focused module (paths, scheduler_service, board_api,
sse, chat_api.routes, goals_api, index_render) and only static-file
assembly and the settings helpers live here. The workspace registry
(`/api/workspaces*`) is NOT routed here: it belongs to the control
plane (control_plane.py); registry paths 404 on a workspace server.
"""

from __future__ import annotations

import json
import logging
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

import ralphman.board_api as board_api
import ralphman.chat_api as chat_api
from ralphman.chat_api import routes as chat_api_routes
import ralphman.goals_api as goals_api
from ralphman.events import api as events_api
import ralphman.health_api as health_api
from . import index_render
import ralphman.paths as paths
import ralphman.prompts_api as prompts_api
import ralphman.settings as settings_pkg
import ralphman.scheduler_service as scheduler_service
from . import static_files
import ralphman.status_api as status_api
import ralphman.sse as sse

#: Generic request-body cap; ``_read_body`` doubles it. Routes that
#: legitimately carry larger payloads (the chat messages route, which
#: accepts base64 image attachments) pass an explicit ``max_bytes``.
MAX_FILE_SIZE = goals_api.MAX_FILE_SIZE


# --------------------------------------------------------------------------
# Loop settings helpers
# --------------------------------------------------------------------------

def get_settings() -> dict:
    """Return the current loop settings (defaults merged in)."""
    return chat_api.get_settings()


def save_settings(data) -> dict:
    """Validate and save loop settings.

    Changes apply to the next loop: the loop re-reads the settings file
    when it starts, so saving while a loop runs is allowed.
    """
    return paths.get_settings_store().save(data)


def skills_payload() -> dict:
    """The ``/api/skills`` response: entries plus the effective maps.

    ``skills`` is the full per-consumer listing — the same
    ``list_all_skills`` entries computed once for each consumer
    (``chat``, ``loop``, and ``subagent``) — so each entry carries
    ``enabled_chat`` / ``enabled_loop`` / ``enabled_subagent`` and the
    settings UI can seed every checkbox column from one request.
    ``maps`` mirrors the effective per-consumer enable state (every
    skill name, boolean) for clients that want the maps directly.
    Disabled skills stay listed so they remain re-enableable.
    """
    from ralphman.shared.skills import (list_all_skills, LOOP_DEFAULT_DISABLED,
                               SUBAGENT_DEFAULT_DISABLED)
    settings = get_settings()
    entries = {entry["name"]: entry for entry in list_all_skills(
        paths.ROOT_DIR, settings=settings, consumer="chat")}
    for consumer in ("loop", "subagent"):
        for entry in list_all_skills(paths.ROOT_DIR, settings=settings,
                                     consumer=consumer):
            base = entries.setdefault(entry["name"], {
                "name": entry["name"],
                "description": entry["description"],
                "origin": entry["origin"],
            })
            base["enabled_" + consumer] = entry["enabled"]
    defaults_disabled = {
        "loop": LOOP_DEFAULT_DISABLED,
        "subagent": SUBAGENT_DEFAULT_DISABLED,
    }
    for entry in entries.values():
        entry.setdefault("enabled_chat", entry.pop("enabled", True))
        for consumer, disabled in defaults_disabled.items():
            entry.setdefault("enabled_" + consumer,
                             entry["name"] not in disabled)
    listing = [entries[name] for name in sorted(entries)]
    maps = {
        consumer: {entry["name"]: bool(entry["enabled_" + consumer])
                   for entry in listing}
        for consumer in ("chat", "loop", "subagent")
    }
    return {"skills": listing, "maps": maps}


# --------------------------------------------------------------------------
# HTTP handler
# --------------------------------------------------------------------------

class RalphManServer(ThreadingHTTPServer):
    """ThreadingHTTPServer that logs unhandled request errors.

    The stdlib default ``handle_error`` only ``print()``s a traceback
    to stderr, so an exception escaping a route handler (one the
    handler does not map to a status code) leaves no record in
    ``server.log`` once the console window is gone. This override
    turns the same event into a log record with full traceback — the
    file carries it, the console mirrors it — including the request
    line the handler stashed on the server while it was in flight.

    The server remembers the address it bound to (``bound_host`` /
    ``bound_port``) so ``/api/status`` can report it.
    """

    #: The in-flight request description, set by the handler; None
    #: when no request is being processed.
    _current_request = None

    def handle_error(self, request, client_address):
        logger = logging.getLogger("ralphman.server.request")
        which = self._current_request or "(unknown request)"
        logger.error("unhandled exception serving %s from %s",
                     which, client_address, exc_info=True)


class RalphManHandler(BaseHTTPRequestHandler):
    server_version = "RalphMan/1.0"

    # -- helpers -----------------------------------------------------------

    def log_message(self, fmt, *args):  # keep console quiet
        pass

    def parse_request(self):
        """Stash the parsed request line so handle_error can name it.

        ``parse_request`` is where the stdlib sets ``self.command`` and
        ``self.path`` from the request line; capturing them here (the
        only point both exist) lets :meth:`RalphManServer.handle_error`
        report WHICH request crashed. The stash is cleared when the
        request completes normally (see ``handle_one_request``).
        """
        result = super().parse_request()
        if result and getattr(self, "command", None):
            self.server._current_request = "%s %s" % (
                self.command, self.path)
        return result

    def handle_one_request(self):
        """Clear the request stash once a request completes normally.

        The stash is reset only on normal completion: on the error
        path the exception escapes to ThreadingMixIn, which calls
        ``handle_error`` AFTER this frame unwinds — a finally-clear
        would wipe the stash before ``handle_error`` reads it, and
        every failure would report "(unknown request)". A stale stash
        is harmless: ``parse_request`` overwrites it on the next
        request.

        Also drains any request body the route left unread (see
        :meth:`_drain_unread_request_body`), covering both the
        close-after-response path and the HTTP/1.1 keep-alive loop.

        A connection that never delivered a parsable request line
        (raw TCP probe, garbage bytes, immediate close) leaves
        ``self.headers`` unset because parsing failed before it was
        assigned, and the stdlib marks it for close. That close is
        deferred to the ``while not self.close_connection`` loop in
        ``BaseRequestHandler.handle`` — after this frame returns — so
        the drain would run on it anyway; the drain must not, because
        ``self.headers`` does not exist yet. Drain only when a
        request was actually parsed; on the malformed path the
        warning below identifies the connection and the deferred
        close ends it cleanly without a traceback.
        """
        result = super().handle_one_request()
        self.server._current_request = None
        if getattr(self, "headers", None) is not None:
            self._drain_unread_request_body()
        elif self.close_connection:
            logging.getLogger("ralphman.server.request").warning(
                "malformed connection from %s: no valid HTTP request "
                "line; closing", self.client_address)
        return result

    def _send_json(self, obj, status=200):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_error_json(self, message, status=400):
        self._send_json({"error": message}, status)

    def _read_body(self, max_bytes: int = None) -> bytes:
        """Read the request body, capped at ``max_bytes``.

        The default cap is the generic one (twice ``MAX_FILE_SIZE``);
        routes that legitimately carry larger payloads (the chat
        messages route, which accepts base64 image attachments) pass an
        explicit ``max_bytes``.
        """
        if max_bytes is None:
            max_bytes = MAX_FILE_SIZE * 2
        length = int(self.headers.get("Content-Length") or 0)
        if length > max_bytes:
            # Drain the body before raising: closing the connection with
            # unread request data pending makes Windows reset the socket,
            # which destroys the error response the client is waiting for.
            remaining = length
            while remaining > 0:
                chunk = self.rfile.read(min(remaining, 65536))
                if not chunk:
                    break
                remaining -= len(chunk)
            raise ValueError("Request body too large.")
        return self.rfile.read(length)

    def _discard_request_body(self):
        """Drain any pending request body on a path that ignores it.

        Closing a connection with unread request data pending makes
        Windows reset the socket (WinError 10053), which can destroy the
        error response the client is waiting for. Every 404 path on a
        verb that may carry a body must drain it first.
        """
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length > 0:
            self.rfile.read(length)

    def _drain_unread_request_body(self):
        """Discard a request body the route left unread, and log it.

        Some routes answer without reading the body (the stop routes
        treat the body as decoration): the client — the web UI and the
        chat-endpoints test harness both POST a small JSON object —
        has already sent it, and leaving it unread makes Windows RST
        the connection on close (WinError 10053), which the client can
        observe as a spurious connection abort on this or the next
        request. This per-request drain (called from
        :meth:`handle_one_request`) is the backstop: the 404 paths
        drain explicitly (see :meth:`_discard_request_body`), and any
        route that ignores a body gets the same treatment here.

        A drain that fails (client already gone) is best-effort: the
        connection is dying either way, so it is logged at debug and
        never changes the response. Because the pending body is by
        definition input the route ignored, a non-empty drain is also
        logged as a diagnostic — a route silently ignoring a client's
        payload deserves a record.
        """
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            return
        try:
            self.rfile.read(length)
        except OSError:
            logging.getLogger("ralphman.server.request").debug(
                "request body drain failed (client gone); "
                "connection will die on close", exc_info=True)
            return
        logging.getLogger("ralphman.server.request").debug(
            "route did not read the %d-byte request body; discarded",
            length)

    # -- static files ------------------------------------------------------

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/api/settings":
            try:
                # ``defaults`` is the built-in default settings dict (what
                # a fresh install would have), additive next to the
                # current ``settings``; the client uses it to drive the
                # modified-marker baselines on the Settings screen.
                return self._send_json({"settings": get_settings(),
                                        "defaults": settings_pkg.default_settings()})
            except ValueError as exc:
                return self._send_error_json(str(exc), 500)
        if path == "/api/skills":
            try:
                return self._send_json(skills_payload())
            except ValueError as exc:
                return self._send_error_json(str(exc), 500)
        if path == "/api/tool-icons":
            # The per-tool icon catalog for the client's tool bubbles,
            # sourced from the tool registries (tools/support/tool_icons.py).
            from tools.support.tool_icons import tool_icon_catalog
            return self._send_json({"icons": tool_icon_catalog()})
        if path == "/api/events":
            return self._serve_sse()
        if path == "/api/events/queue" or path == "/api/events/dead-letter":
            return events_api.handle_events_get(self, path, parsed)
        if path == "/api/board" or path == "/api/board/history" \
                or path.startswith("/api/board/cards/") \
                or path == "/api/board/features" \
                or path.startswith("/api/board/features/"):
            return board_api.handle_board_get(self, path, parsed)
        if path == "/api/prompts" or path.startswith("/api/prompts/"):
            return prompts_api.handle_prompts_get(self, path, parsed)
        if path == "/api/health":
            return health_api.handle_health_get(self, path, parsed)
        if path == "/api/status":
            return self._send_json(status_api.instance_status(self.server))
        if path == "/api/scheduler/status":
            return self._send_json(scheduler_service.scheduler_status())
        # /api/workspaces* is deliberately absent: the registry and
        # supervision routes belong to the control plane (control_plane.py);
        # a workspace server answers them with the 404 below.
        if path == "/api/chat-image" or (
                len(path.split("/")) == 5 and path.endswith("/image")):
            # Guarded image bytes by path (the read_image fallback for
            # the chat view and the loop log surfaces). The chat-scoped
            # shape is exactly /api/chats/<id>/image (five segments —
            # a chat literally named "image" still routes here and its
            # id 404s inside the handler like any unknown id); the
            # handler answers.
            from ralphman.chat_api import image_file as chat_api_image_file
            return chat_api_image_file.handle_image_get(self, path, parsed)
        if path == "/api/chats" or path.startswith("/api/chats/"):
            return chat_api_routes.handle_chats_get(self, path, parsed)
        if path == "/api/runs" or path.startswith("/api/runs/"):
            return goals_api.handle_runs_get(self, path, parsed)
        if path == "/" or path == "/index.html":
            return self._serve_index()
        return self._serve_static(path.lstrip("/"), None)

    def _serve_index(self):
        """Serve the assembled index page (skeleton + partials)."""
        return self._serve_assembled("index.html", "partials")

    def _serve_assembled(self, skeleton, partials_subdir):
        """Serve an assembled page: skeleton template + partials."""
        try:
            data = index_render._render_index(skeleton, partials_subdir)
        except (OSError, ValueError) as exc:
            message = ("Index render failed: %s" % exc).encode("utf-8")
            self.send_response(500)
            self._simple_headers("text/plain; charset=utf-8", len(message))
            self.wfile.write(message)
            return
        self.send_response(200)
        # The page must not be served from a stale browser cache.
        self._simple_headers("text/html; charset=utf-8", len(data))
        self.wfile.write(data)

    def _simple_headers(self, content_type, length):
        """Send Content-Type + Content-Length + no-cache, then headers."""
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()

    def _serve_static(self, rel_path, content_type):
        safe = os.path.normpath(rel_path).replace("\\", "/")
        if safe.startswith("..") or safe.startswith("/"):
            return self._send_error_json("Not found", 404)
        full = os.path.join(paths.STATIC_DIR, safe)
        if not os.path.isfile(full):
            return self._send_error_json("Not found", 404)
        if content_type is None:
            content_type = static_files.guess_type(full)
        try:
            with open(full, "rb") as fh:
                data = fh.read()
        except OSError:
            return self._send_error_json("Not found", 404)
        self.send_response(200)
        # Static assets (CSS/JS/HTML) must not be served from a stale
        # browser cache after fixes ship.
        self._simple_headers(content_type, len(data))
        self.wfile.write(data)

    # -- Server-Sent Events --------------------------------------------------

    def _serve_sse(self):
        """Stream events over Server-Sent Events (delegates to sse.serve_sse)."""
        return sse.serve_sse(self)

    def _validate_sse_channel(self, channel: str) -> bool:
        """Validate a board-scoped SSE channel name (delegates to sse)."""
        return sse.validate_sse_channel(self, channel)

    def do_POST(self):
        parsed = urlparse(self.path)
        if parsed.path == "/api/settings":
            try:
                body = json.loads(self._read_body() or b"{}")
                saved = save_settings(body)
                return self._send_json({"ok": True, "settings": saved})
            except ValueError as exc:
                return self._send_error_json(str(exc), 400)
        if parsed.path == "/api/board/cards" \
                or parsed.path.startswith("/api/board/cards/") \
                or parsed.path == "/api/board/features" \
                or parsed.path.startswith("/api/board/features/"):
            return board_api.handle_board_post(self, parsed.path, parsed)
        if parsed.path == "/api/scheduler/start":
            ok, message = scheduler_service.scheduler_start()
            return self._send_json({"ok": ok, "message": message},
                                   200 if ok else 409)
        if parsed.path == "/api/coordinator/start":
            ok, message = scheduler_service.coordinator_start()
            return self._send_json({"ok": ok, "message": message},
                                   200 if ok else 409)
        if parsed.path == "/api/system/start":
            ok, message = scheduler_service.system_start()
            return self._send_json({"ok": ok, "message": message},
                                   200 if ok else 409)
        if parsed.path == "/api/explain-command":
            # Generic one-shot command explanation (the loop log
            # surfaces' Explain affordance); sibling of the chat-scoped
            # route below.
            return chat_api_routes.handle_explain_command_generic(self)
        if parsed.path == "/api/chats" \
                or parsed.path.startswith("/api/chats/"):
            return chat_api_routes.handle_chats_post(self, parsed.path, parsed)
        self._discard_request_body()
        return self._send_error_json("Not found", 404)

    def do_PUT(self):
        parsed = urlparse(self.path)
        if parsed.path.startswith("/api/board/features/"):
            return board_api.handle_feature_put(self, parsed.path, parsed)
        if parsed.path.startswith("/api/board/cards/"):
            return board_api.handle_board_put(self, parsed.path, parsed)
        self._discard_request_body()
        return self._send_error_json("Not found", 404)

    def do_DELETE(self):
        parsed = urlparse(self.path)
        if parsed.path == "/api/scheduler/stop":
            ok, message = scheduler_service.scheduler_stop()
            return self._send_json({"ok": ok, "message": message},
                                   200 if ok else 409)
        if parsed.path == "/api/coordinator/stop":
            ok, message = scheduler_service.coordinator_stop()
            return self._send_json({"ok": ok, "message": message},
                                   200 if ok else 409)
        if parsed.path == "/api/system/stop":
            ok, message = scheduler_service.system_stop()
            return self._send_json({"ok": ok, "message": message},
                                   200 if ok else 409)
        if parsed.path.startswith("/api/board/features/"):
            return board_api.handle_feature_delete(self, parsed.path, parsed)
        if parsed.path.startswith("/api/board/cards/"):
            return board_api.handle_board_delete(self, parsed.path, parsed)
        if parsed.path.startswith("/api/chats/"):
            return chat_api_routes.handle_chats_delete(self, parsed.path, parsed)
        self._discard_request_body()
        return self._send_error_json("Not found", 404)
