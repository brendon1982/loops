#!/usr/bin/env python3
"""RalphMan - dependency free web UI for managing Ralph.

Serves a single page application (static/index.html) and a small JSON API
built on Python's built-in http.server.

The HTTP handler, the server class and the loop-settings helpers live
in ``server_support/server_handler.py`` (moved out so this module
stays small); this
module keeps the entry point (``main()`` and the shutdown backstops)
and re-exports the names the tests and other modules rely on.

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
import logging
import signal
import sys

import ralphman.chat_api as chat_api
import ralphman.data_dir_lock as data_dir_lock
import ralphman.goals_api as goals_api
import ralphman.logging_setup as logging_setup
import ralphman.paths as paths
import ralphman.processes as processes
import ralphman.scheduler_service as scheduler_service
import ralphman.status_api as status_api

# The handler, the server class and the settings helpers live in
# server_support/server_handler.py; they are re-exported here so
# existing
# ``server.RalphManHandler`` / ``server.RalphManServer`` /
# ``server.get_settings`` / ``server.save_settings`` references (tests,
# ``main()``, log_exporter.config) keep resolving through this module.
from ralphman.server_support.server_handler import (  # noqa: F401
    RalphManHandler,
    RalphManServer,
    get_settings,
    save_settings,
)

# Re-exported so tests (and the handler) can catch a busy chat.
TurnBusyError = chat_api.TurnBusyError

# Re-exported for backwards compatibility: the runs/log-history helpers
# live in goals_api.py.
MAX_FILE_SIZE = goals_api.MAX_FILE_SIZE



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
    dispatcher, chat consumer, card-link consumer, subagent worker),
    the browser heartbeat ticker, the liveness watchdog — with one
    immediate pass (reviving anything that died in a previous
    shutdown race) plus the stuck-chat sweep it would otherwise defer
    — and finally the health aggregator so ``/api/health`` always has
    a snapshot. The subagent worker starts at boot like the other
    consumers: a queued brief is durable work that must drain (and
    publish its health heartbeat) whether or not "Start work" was
    ever pressed — a parked chat's delivery can never fire without it.
    """
    scheduler_service.get_scheduler().recover()
    scheduler_service.get_coordinator().recover()
    scheduler_service.get_log_exporter().start()
    scheduler_service.get_watch_dispatcher().start()
    scheduler_service.get_chat_consumer().start()
    scheduler_service.get_card_link_consumer().start()
    scheduler_service.get_subagent_worker().start()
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
                        help="Instance name; suffixes the chat/board/settings "
                             "files and server log so multiple servers can run "
                             "side by side.")
    parser.add_argument("--data-dir", default=None,
                        help="Data directory for pid/log/settings/chat "
                             "files (default: ralphman/data).")
    parser.add_argument("--worktree-root", default=None,
                        help="Directory the feature git worktrees are "
                             "created under (default: <root>/.worktrees).")
    parser.add_argument("--control-plane-url", default=None,
                        help="URL of this workspace's control-plane "
                             "registry entry; /api/status reports it "
                             "(None when unset).")
    args = parser.parse_args()
    paths.configure(root=args.root, instance=args.instance,
                    data_dir=args.data_dir,
                    worktree_root=args.worktree_root)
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
    # Remember the bound address and the control-plane URL: /api/status
    # reports both.
    server.bound_host, server.bound_port = args.host, args.port
    server.control_plane_url = args.control_plane_url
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
        # The subagent worker's consumer thread dies with the process
        # like every other daemon consumer; stopping it explicitly
        # lets an in-flight run observe its stop event and unwind
        # (the delivery hook never fires — the next boot's recovery
        # resumes the run, per the worker's recovery contract).
        try:
            scheduler_service.get_subagent_worker().stop()
        except Exception:
            log.debug("subagent worker stop failed", exc_info=True)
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
