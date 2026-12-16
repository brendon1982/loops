#!/usr/bin/env python3
"""Logging setup for the RalphMan server.

The server previously had no error logging at all: a background thread
that crashed left no trace (the 13:09 scheduler-loop death went
unrecorded). This module installs a single configured logging setup so
every ``logging.getLogger(...)`` record reaches a rotating log file
AND the console (stderr): the file carries the durable record, the
console mirrors everything so the operator sees the full stream live.

Nothing is configured at import time — only ``main()`` calls
:func:`setup_logging`, so importing this module (or any module that
imports it) has no side effects and tests stay isolated.
"""

from __future__ import annotations

import logging
import os
import sys
import threading
from logging.handlers import RotatingFileHandler

try:
    import paths
except ImportError:  # running with ralphman/ itself on sys.path (server)
    pass

# Guard against duplicate handlers when setup_logging() is called more
# than once (e.g. tests reconfiguring into fresh temp dirs).
_configured = False

# Rotation policy: 5 MB per file, 3 backups — the log cannot grow
# unbounded (max ~20 MB including backups).
_MAX_BYTES = 5 * 1024 * 1024
_BACKUP_COUNT = 3

_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"


def setup_logging(level=logging.INFO) -> None:
    """Configure the root logger to write timestamped records to
    ``paths.SERVER_LOG`` and mirror every record to stderr.

    Idempotent: calling it twice does not duplicate handlers. The log
    path is resolved at call time from ``paths.SERVER_LOG`` so
    ``paths.configure()`` (custom data dir / instance suffix) is
    honoured. Never raises: a logging setup failure must not stop the
    server from starting.
    """
    global _configured
    if _configured:
        return
    root = logging.getLogger()
    try:
        log_path = paths.SERVER_LOG
        os.makedirs(os.path.dirname(log_path), exist_ok=True)
        file_handler = RotatingFileHandler(
            log_path, maxBytes=_MAX_BYTES, backupCount=_BACKUP_COUNT,
            encoding="utf-8")
        file_handler.setFormatter(logging.Formatter(_FORMAT))
        root.addHandler(file_handler)
    except OSError:
        # The data directory is unwritable or similar: fall back to
        # stderr-only logging rather than failing startup.
        pass
    # Mirror every record to stderr so the console shows the full log
    # stream live; the file remains the durable record. No explicit
    # stream is passed: logging.StreamHandler then resolves
    # sys.stderr at emit time, so patching sys.stderr in tests is
    # honoured.
    console = logging.StreamHandler()
    console.setFormatter(logging.Formatter(_FORMAT))
    root.addHandler(console)
    root.setLevel(level)
    _configured = True


def install_excepthook() -> None:
    """Log every unhandled thread exception with full traceback.

    Python calls ``threading.excepthook(args)`` for any exception that
    escapes a thread's target function. Installing this hook at startup
    is the global safety net: every background thread crash in the
    server — scheduler, coordinator, consumers, or anything added later
    — gets recorded, even the ones nobody thought to wrap.

    The hook only logs; Python's default behavior (the thread dies) is
    unchanged. It never raises itself: a broken logger must not crash
    the process further.
    """
    def _hook(args):
        try:
            logger = logging.getLogger("ralphman.excepthook")
            logger.critical(
                "unhandled exception in thread %s",
                getattr(args.thread, "name", "?"),
                exc_info=(args.exc_type, args.exc_value,
                          args.exc_traceback),
            )
        except Exception:  # noqa: BLE001 - the hook must never raise
            pass
    threading.excepthook = _hook


def reset_logging() -> None:
    """Remove every handler this module installed and clear the guard.

    Test-only seam: lets each test re-run :func:`setup_logging` against
    a fresh temp data directory. Not used by production code.
    """
    global _configured
    root = logging.getLogger()
    for handler in list(root.handlers):
        root.removeHandler(handler)
        try:
            handler.close()
        except Exception:  # noqa: BLE001 - best-effort cleanup
            pass
    _configured = False
