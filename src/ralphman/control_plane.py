#!/usr/bin/env python3
"""RalphMan control plane — the thin server for the registry and switcher.

The control plane is a separate process from the workspace servers
(decision 1: one server process per workspace, plus a control plane
holding the registry + switcher). It serves ONLY:

* the workspace registry API (``/api/workspaces`` CRUD + drift +
  instance supervision ``/start|stop|status``) — the routes in
  :mod:`registry.routes`;
* the aggregated per-instance status (``/api/workspaces-status``) the
  switcher view fetches in one request;
* a minimal cross-origin back-channel for workspace pages
  (``/api/workspaces/<id>/peers`` + the peers SSE stream
  ``/api/workspaces/<id>/events`` — :mod:`registry.backchannel`);
* a minimal UI shell (``control_plane.html`` + the switcher view) —
  no board, chat, logs, workspace events, health or settings surface.

It holds the LaunchManager (:mod:`registry.launch`), which launches one
detached ``server.py`` per registry entry; the launcher logs land in
the control plane's own data dir (``LaunchManager._launch_log_path``
resolves through ``paths.DATA_DIR``).

Deliberately thin: this module imports nothing from the board/chat/
scheduler stack. The HTTP handler is a subclass of
``server_support.server_handler.RalphManHandler`` (reusing its JSON/static helpers and
error logging) whose verb methods dispatch ONLY the registry routes,
the aggregated status, the shell and static files — so board/chat
paths are 404 by construction, and a stray call can never open a chat
or board database in this process.

Run with:  python control_plane.py [--port 8100] [--data-dir DIR]

The registry database lives in the control plane's data dir (default
``ralphman/data``; ``--data-dir`` relocates it like any server) —
strictly distinct from every workspace's data location. The data-dir
lock is held exactly like a server's, so a second control plane cannot
serve the same data dir. Shutdown asks every launched instance to stop
first (the instances are detached siblings, so this is courtesy, not
requirement), then releases the lock.
"""

from __future__ import annotations

import argparse
import atexit
import json
import logging
import os
import signal
import sys

# Resolve the sibling modules by file location: ``control_plane`` may be
# imported as ``ralphman.control_plane`` (tests, tooling) or run directly
# as ``control_plane`` (``python control_plane.py``). The direct-run form
# puts ralphman/ itself on sys.path, where the plain names below resolve;
# the package form needs the ralphman/ directory added explicitly. The
# sys.path order deliberately prefers already-importable plain names —
# the same binding discipline every route module follows (see
# registry/routes.py's import comment).
_RALPHMAN_DIR = os.path.dirname(os.path.abspath(__file__))
if _RALPHMAN_DIR not in sys.path:
    sys.path.insert(0, _RALPHMAN_DIR)

import data_dir_lock
import logging_setup
import paths
import registry.routes as registry_routes
from server_support import server_handler
import status_api

#: The control plane's UI shell (assembled from its partials by
#: ``server_support.index_render._render_index``; see
#: ``static/control_plane.html``).
CONTROL_PLANE_SKELETON = "control_plane.html"

#: URL path of the aggregated per-instance status the switcher fetches.
STATUS_ALL_PATH = "/api/workspaces-status"

#: The back-channel routes answer any origin: workspace ids are uuid4
#: and are treated as non-secret capabilities, and the desktop loopback
#: threat model means ``*`` is acceptable for these read-only
#: id-scoped GETs. This header is emitted on the identity GET
#: (``/api/workspaces/<id>``) and on the peers back-channel
#: (``/api/workspaces/<id>/peers``; the SSE peers stream
#: ``/api/workspaces/<id>/events`` sends its own ``*`` header). Every
#: other route on this handler stays same-origin and emits no CORS
#: headers.
CORS_ALLOW_ORIGIN = ("Access-Control-Allow-Origin", "*")


class ControlPlaneHandler(server_handler.RalphManHandler):
    """Registry-only router: the registry routes, the shell, static files.

    Every board/chat/scheduler/events/health/settings route of
    ``RalphManHandler`` is absent here by construction — each verb
    method is overridden, not gated. Unknown API paths fall through to
    the 404 at the end of the method.
    """

    # -- helpers -----------------------------------------------------------

    def _serve_control_plane_index(self):
        """Serve the control plane's UI shell (skeleton + partials)."""
        from server_support import index_render
        try:
            data = index_render._render_index(CONTROL_PLANE_SKELETON,
                                              "partials")
        except (OSError, ValueError) as exc:
            message = ("Index render failed: %s" % exc).encode("utf-8")
            self.send_response(500)
            self._simple_headers("text/plain; charset=utf-8", len(message))
            self.wfile.write(message)
            return
        self.send_response(200)
        self._simple_headers("text/html; charset=utf-8", len(data))
        self.wfile.write(data)

    def _registry_or_404(self):
        """Route one ``/api/workspaces...`` path by method, or None.

        Returns True when the path was served (registry CRUD, drift,
        instance supervision, or the aggregated status), False when it
        is an unknown registry path the caller should 404.
        """
        path = self.path.split("?", 1)[0]
        if path == STATUS_ALL_PATH:
            if self.command != "GET":
                return False
            store = registry_routes.get_registry_store()
            manager = registry_routes.get_launch_manager()
            return self._send_json(
                {"statuses": manager.statuses(store.list_entries())})
        if not path.startswith("/api/workspaces"):
            return False
        if self.command == "GET":
            # Per-entry sub-paths route to their dedicated handlers;
            # ``/drift`` and everything else under the prefix is the
            # registry-wide drift check / list / get.
            prefix = "/api/workspaces/"
            remainder = path[len(prefix):] if path.startswith(prefix) else ""
            if "/" in remainder:
                sub = remainder.split("/", 1)[1]
                if sub == "drift":
                    registry_routes.handle_registry_drift_get(
                        self, path, None)
                    return True
                if sub == "status":
                    registry_routes.handle_workspace_instance_get(
                        self, path, None)
                    return True
                if sub == "peers":
                    # The back-channel peers list (see CORS_ALLOW_ORIGIN):
                    # the workspace page reads the other registry entries
                    # cross-origin.
                    self._cors_identity = True
                    registry_routes.handle_peers_get(self, path, None)
                    return True
                if sub == "events":
                    # The back-channel peers SSE stream (see
                    # registry/backchannel.py); it writes its own
                    # response with the ``*`` header.
                    registry_routes.handle_peers_events_get(
                        self, path, None)
                    return True
            if remainder and remainder not in ("drift", "peers", "events"):
                # The identity back-channel: a page from another origin
                # reads one entry's ``name``. Gate the CORS header to
                # this exact route (see CORS_ALLOW_ORIGIN).
                self._cors_identity = True
            registry_routes.handle_registry_get(self, path, None)
            return True
        if self.command == "POST":
            # Instance-supervision sub-paths (``<id>/start``,
            # ``<id>/stop``) belong to the launch manager's routes;
            # every other path under the prefix is registry CRUD.
            prefix = "/api/workspaces/"
            remainder = path[len(prefix):] if path.startswith(prefix) else ""
            is_instance = "/" in remainder and remainder.split("/", 1)[1] in (
                "start", "stop")
            if is_instance:
                registry_routes.handle_workspace_instance_post(
                    self, path, None)
            else:
                registry_routes.handle_registry_post(self, path, None)
            return True
        if self.command == "PUT":
            if path.startswith("/api/workspaces/"):
                registry_routes.handle_registry_put(self, path, None)
                return True
            return False
        if self.command == "DELETE":
            if path.startswith("/api/workspaces/"):
                registry_routes.handle_registry_delete(self, path, None)
                return True
            return False
        return False

    def _send_json(self, obj, status=200):
        """``RalphManHandler._send_json`` plus the identity-route CORS header.

        The header is emitted only while ``_cors_identity`` is set (the
        single-id GET branch in :meth:`_registry_or_404`) and only for a
        successful response, so list/CRUD/drift/status and every error
        stay header-free. The base class is untouched: the workspace
        servers keep sending no CORS headers.
        """
        body = json.dumps(obj).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        if getattr(self, "_cors_identity", False) and status == 200:
            self.send_header(*CORS_ALLOW_ORIGIN)
        self.end_headers()
        self.wfile.write(body)

    # -- verb methods --------------------------------------------------------

    def do_GET(self):
        # Reset per request: the flag may only be set by this request's
        # own routing (connections are normally per-request, but a
        # keep-alive client must not inherit the previous response's
        # CORS state).
        self._cors_identity = False
        if self.path in ("/", "/index.html"):
            return self._serve_control_plane_index()
        if self._registry_or_404():
            return
        return self._serve_static(self.path.lstrip("/"), None)

    def do_POST(self):
        if self._registry_or_404():
            return
        self._discard_request_body()
        return self._send_error_json("Not found", 404)

    def do_PUT(self):
        if self._registry_or_404():
            return
        self._discard_request_body()
        return self._send_error_json("Not found", 404)

    def do_DELETE(self):
        if self._registry_or_404():
            return
        self._discard_request_body()
        return self._send_error_json("Not found", 404)


def _shutdown_instances_and_release(lock):
    """Ask every launched instance to stop, then release the data-dir lock.

    The instances are detached siblings (their own process groups), so
    stopping them is courtesy teardown — a control plane that dies
    leaves them running. Best-effort: a failed stop never blocks the
    lock release or the shutdown itself.
    """
    log = logging.getLogger("ralphman.control_plane")
    # Same plain-name binding discipline as the module's top-level
    # imports: one ``registry.backchannel`` module object, so this flag
    # is the one the open peers streams watch.
    import registry.backchannel as backchannel
    backchannel.request_shutdown()
    manager = getattr(paths, "launch_manager", None)
    store = getattr(paths, "registry_store", None)
    if manager is not None and store is not None:
        try:
            manager.shutdown(store.list_entries())
        except Exception:  # noqa: BLE001 - teardown must never raise
            log.debug("instance shutdown during control-plane stop failed",
                      exc_info=True)
    data_dir_lock.release_data_dir_lock(lock)
    logging.getLogger("ralphman.server").debug(
        "control-plane shutdown complete")


def install_shutdown_handlers(dir_lock):
    """Register the shutdown backstops (SIGTERM handler + atexit).

    Mirrors ``server.install_shutdown_handlers`` but the shutdown path
    also stops the launched instances: SIGTERM raises SystemExit which
    unwinds ``serve_forever`` into ``main()``'s finally block; the
    atexit backstop covers any other normal interpreter exit
    (idempotent — both paths release the same lock).
    """
    def _handle_sigterm(signum, frame):
        # Never raise anything but SystemExit: stop serve_forever so
        # the finally block in main() performs the clean shutdown.
        raise SystemExit(0)

    try:
        signal.signal(signal.SIGTERM, _handle_sigterm)
    except (ValueError, OSError, AttributeError):
        # Not the main thread, or the platform has no SIGTERM.
        pass

    atexit.register(_shutdown_instances_and_release, dir_lock)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="RalphMan control plane (registry + switcher + launch)")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8100)
    parser.add_argument("--data-dir", default=None,
                        help="Control plane data directory: the registry "
                             "database, launcher logs and the control "
                             "plane's own log (default: ralphman/data). "
                             "Strictly distinct from every workspace's "
                             "data location.")
    args = parser.parse_args(argv)
    # The control plane has no workspace root and no instance name: the
    # registry is the only persistent surface, and it resolves through
    # paths.DATA_DIR (registry.routes.get_registry_store). lazy_stores
    # keeps configure() from building the chat store (and thus creating
    # chats.db): this process never serves chat or board.
    paths.configure(data_dir=args.data_dir, lazy_stores=True)
    logging_setup.setup_logging()
    # Same data-dir lock discipline as a server: exactly one control
    # plane may operate on a data directory at a time.
    try:
        dir_lock = data_dir_lock.acquire_data_dir_lock()
    except data_dir_lock.DataDirLockedError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    logging_setup.install_excepthook()
    log = logging.getLogger("ralphman.control_plane")

    # Tests may swap the server class (see test_control_plane.py); the
    # bare name below resolves against the module globals at call time.
    server_handler.RalphManServer.daemon_threads = True
    try:
        server = server_handler.RalphManServer(
            (args.host, args.port), ControlPlaneHandler)
    except OSError:
        print(status_api.port_in_use_message(args.host, args.port),
              file=sys.stderr)
        data_dir_lock.release_data_dir_lock(dir_lock)
        return 1
    server.bound_host, server.bound_port = args.host, args.port
    # Hand the bound address to the launch manager so every launched
    # instance gets its ``--control-plane-url``. The manager may
    # already exist (a lazily-constructed one stashed by an earlier
    # request); set the attribute either way — it drives argv at
    # launch time, and the control plane's address cannot change
    # between construction and the first launch.
    launch_manager = registry_routes.get_launch_manager()
    launch_manager.control_plane_host = args.host
    launch_manager.control_plane_port = args.port
    install_shutdown_handlers(dir_lock)
    log.info("RalphMan control plane serving on http://%s:%d",
             args.host, args.port)
    try:
        server.serve_forever()
    except (KeyboardInterrupt, SystemExit):
        log.info("RalphMan control plane shutting down.")
    finally:
        # Instances first, then the lock (it covers the data dir, and
        # the server log inside it is closed after the lock goes —
        # the same ordering server.py's main() follows).
        _shutdown_instances_and_release(dir_lock)
        import server
        server._close_log_handlers()
    return 0


if __name__ == "__main__":
    sys.exit(main())
