#!/usr/bin/env python3
"""RalphMan - dependency free web UI for managing Ralph.

Serves a single page application (static/index.html) and a small JSON API
built on Python's built-in http.server.

This module is a thin HTTP router: the
handler delegates to the focused modules (paths, processes,
scheduler_service, board_api, sse, chat_api, index_render) and keeps
only the routing, the static file serving, the settings helpers and
``main()``.

Run with:  python server.py [--port 8000]

Shutdown reliability: the clean shutdown path (stop the
server, then ``processes.shutdown_all()``) runs on Ctrl+C, on SIGTERM
(POSIX) and on any normal interpreter exit (an ``atexit`` backstop).
On Windows, closing the console window or ``taskkill /F`` cannot be
catched by a signal handler; a forced kill still loses the in-flight
turn tail — an accepted limitation, since the per-message commit in
``chats.py::add_message`` keeps everything already persisted.
"""

from __future__ import annotations

import argparse
import atexit
import json
import logging
import os
import signal
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

import board_api
import chat_api
import events_api
import chat_api_routes
import goals_api
import health_api
import index_render
import logging_setup
import paths
import processes
import scheduler_service
import static_files
import status_api
import data_dir_lock
import sse

# Re-exported so tests (and the handler) can catch a busy chat.
TurnBusyError = chat_api.TurnBusyError

# Re-exported for backwards compatibility: the runs/log-history helpers
# now live in goals_api.py; the handler calls them through this module.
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
        """
        result = super().handle_one_request()
        self.server._current_request = None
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

    # -- static files ------------------------------------------------------

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/api/settings":
            try:
                return self._send_json({"settings": get_settings()})
            except ValueError as exc:
                return self._send_error_json(str(exc), 500)
        if path == "/api/events":
            return self._serve_sse()
        if path == "/api/events/queue" or path == "/api/events/dead-letter":
            return events_api.handle_events_get(self, path, parsed)
        if path == "/api/board" or path == "/api/board/history" \
                or path.startswith("/api/board/cards/") \
                or path == "/api/board/features" \
                or path.startswith("/api/board/features/"):
            return board_api.handle_board_get(self, path, parsed)
        if path == "/api/health":
            return health_api.handle_health_get(self, path, parsed)
        if path == "/api/status":
            return self._send_json(status_api.instance_status(self.server))
        if path == "/api/scheduler/status":
            return self._send_json(scheduler_service.scheduler_status())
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
        if parsed.path == "/api/chats" \
                or parsed.path.startswith("/api/chats/"):
            return chat_api_routes.handle_chats_post(self, parsed.path, parsed)
        return self._send_error_json("Not found", 404)

    def do_PUT(self):
        parsed = urlparse(self.path)
        if parsed.path.startswith("/api/board/features/"):
            return board_api.handle_feature_put(self, parsed.path, parsed)
        if parsed.path.startswith("/api/board/cards/"):
            return board_api.handle_board_put(self, parsed.path, parsed)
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
        return self._send_error_json("Not found", 404)


# --------------------------------------------------------------------------
# Entry point
# --------------------------------------------------------------------------

def install_shutdown_handlers():
    """Register the shutdown backstops (SIGTERM handler + atexit).

    * SIGTERM (POSIX) triggers the same clean shutdown as Ctrl+C: the
      handler raises SystemExit, which unwinds ``serve_forever`` so the
      ``finally`` block in ``main()`` runs ``processes.shutdown_all()``.
      The handler never raises anything other than that SystemExit.
    * An ``atexit`` backstop runs ``processes.shutdown_all`` on any
      normal interpreter exit, exactly once (shutdown_all is idempotent).

    On Windows, console-close and ``taskkill /F`` cannot be caught here;
    see the module docstring.
    """
    def _handle_sigterm(signum, frame):
        # Never raise anything but SystemExit: stop serve_forever so the
        # finally block in main() performs the clean shutdown.
        raise SystemExit(0)

    try:
        signal.signal(signal.SIGTERM, _handle_sigterm)
    except (ValueError, OSError, AttributeError):
        # Not the main thread, or the platform has no SIGTERM.
        pass

    atexit.register(processes.shutdown_all)


def _close_log_handlers() -> None:
    """Close and detach root-logger handlers (best-effort shutdown).

    The data-dir lock covers the server log inside DATA_DIR, so the
    log file handle must be released before the lock goes — on clean
    shutdown and on the contended-start exit alike. Never raises.
    """
    root = logging.getLogger()
    for handler in list(root.handlers):
        try:
            root.removeHandler(handler)
            handler.close()
        except Exception:  # noqa: BLE001 - shutdown must never raise
            logging.getLogger("ralphman.server").debug(
                "log handler close failed", exc_info=True)


def _start_subsystems():
    """Run startup recovery and start every background subsystem.

    Recovery first: wip cards are classified against liveness
    evidence (only dead ones fail), and features stranded in retired
    statuses are remapped. Then the consumers (log exporter, watch
    dispatcher, chat consumer, card-link consumer), the browser
    heartbeat ticker, the liveness watchdog — with one immediate pass
    (reviving anything that died in a previous shutdown race) plus
    the stuck-chat sweep it would otherwise defer — and finally the
    health aggregator so ``/api/health`` always has a snapshot.
    """
    scheduler_service.get_scheduler().recover()
    scheduler_service.get_coordinator().recover()
    scheduler_service.get_log_exporter().start()
    scheduler_service.get_watch_dispatcher().start()
    scheduler_service.get_chat_consumer().start()
    scheduler_service.get_card_link_consumer().start()
    scheduler_service.start_browser_heartbeat()
    scheduler_service.start_watchdog()
    scheduler_service.run_watchdog_pass()
    scheduler_service.run_stuck_chat_sweep()
    scheduler_service.get_health_aggregator()


def main():
    parser = argparse.ArgumentParser(description="RalphMan web UI")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--root", default=None,
                        help="Workspace directory to manage "
                             "(default: the directory containing ralphman).")
    parser.add_argument("--instance", default=None,
                        help="Instance name; suffixes the pid/log/settings "
                             "files so multiple servers can run side by side.")
    parser.add_argument("--data-dir", default=None,
                        help="Data directory for pid/log/settings/chat "
                             "files (default: ralphman/data).")
    args = parser.parse_args()
    paths.configure(root=args.root, instance=args.instance,
                    data_dir=args.data_dir)
    # Error logging foundation: configure the root logger to
    # write timestamped records to paths.SERVER_LOG (WARNING+ mirrored
    # to stderr) before any subsystem starts, so a background thread
    # crash is never unrecorded again.
    logging_setup.setup_logging()
    # Hard data-dir lock: exactly one server may operate on a data
    # directory at a time. Acquired before any subsystem touches the
    # directory (logging writes server.log inside it); a contended
    # start exits non-zero with an actionable message instead. The lock
    # dies with this process, so a crash can never wedge the directory.
    try:
        dir_lock = data_dir_lock.acquire_data_dir_lock()
    except data_dir_lock.DataDirLockedError as exc:
        # logging_setup may already have installed a file handler on
        # the data-dir log; print first, then close handlers best
        # effort so the exit code is the report.
        print(str(exc), file=sys.stderr)
        _close_log_handlers()
        return 1
    # Global thread safety net: any exception that escapes a
    # thread's target function is logged with full traceback instead of
    # killing the daemon thread silently.
    logging_setup.install_excepthook()
    log = logging.getLogger("ralphman.server")

    _start_subsystems()
    # Tests that drive main() without binding a real socket swap
    # ``server.RalphManServer`` with a fake (see test_server_configure
    # / test_logging_isolation); the bare name below resolves against
    # the module globals at call time, so the swap is honoured.
    RalphManServer.daemon_threads = True
    # The listen port may be taken by another instance: fail fast with
    # an actionable message instead of a bare bind traceback. Nothing
    # was started yet, so only the data-dir lock needs releasing.
    try:
        server = RalphManServer((args.host, args.port), RalphManHandler)
    except OSError:
        print(status_api.port_in_use_message(args.host, args.port),
              file=sys.stderr)
        data_dir_lock.release_data_dir_lock(dir_lock)
        _close_log_handlers()
        return 1
    # Remember the bound address: /api/status reports it.
    server.bound_host, server.bound_port = args.host, args.port
    install_shutdown_handlers()
    log.info("RalphMan serving on http://%s:%d", args.host, args.port)
    try:
        server.serve_forever()
    except (KeyboardInterrupt, SystemExit):
        log.info("RalphMan shutting down.")
    finally:
        processes.shutdown_all()
        # Browser teardown: stop the heartbeat ticker first, then
        # release leases and stop the pool. Best-effort; never raise.
        try:
            scheduler_service.stop_browser_heartbeat()
        except Exception:
            log.debug("browser heartbeat stop failed", exc_info=True)
        try:
            from ralphman.browser.runtime import shutdown_browser
            shutdown_browser()
        except Exception:
            log.debug("browser shutdown failed", exc_info=True)
        # Release the data-dir lock last: it covers the whole data
        # directory, so every writer inside it must be down first.
        data_dir_lock.release_data_dir_lock(dir_lock)
        _close_log_handlers()


if __name__ == "__main__":
    sys.exit(main())
