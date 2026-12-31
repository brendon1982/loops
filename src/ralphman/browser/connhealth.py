"""Classifying the "the browser connection died" exception family.

Playwright raises its connection-dead errors under different classes
depending on where the failure lands (``TargetClosedError``,
``Error: Connection closed``, driver-level connection errors, ...).
The tool boundary must never surface a raw Playwright traceback, so
the session and tools layers share ONE predicate that recognises the
family structurally — by class name anywhere in the MRO and by the
canonical message substrings — without importing Playwright (the
package is optional at import time and the predicate must work on
test fakes too).
"""

from __future__ import annotations

import logging
import os
import sys
from typing import Any, Optional
from collections.abc import Callable

logger = logging.getLogger(__name__)

__all__ = [
    "default_health_probe",
    "is_connection_dead_error",
    "pid_is_alive",
    "process_alive",
]

#: Driver-health probe protocol: ``probe(playwright) -> bool``. The
#: production probe asks the driver whether its connection is alive;
#: tests inject a fake so the dead-driver path is deterministic.
HealthProbe = Callable[[Any], bool]


def default_health_probe(playwright: Any) -> bool:
    """True when the Playwright driver's connection is still alive.

    Playwright's sync/async ``Playwright`` drivers do not all expose
    ``is_connected`` directly; the canonical signal lives on the live
    browser handles. Probe in order of preference: the driver's own
    hook (when present, it is authoritative), then any currently open
    browser handle. A driver that has been ``stop()``-ed still carries
    the hook and reports False, so a stopped driver is detected.
    """
    hook = getattr(playwright, "is_connected", None)
    if callable(hook):
        try:
            return bool(hook())
        except Exception:
            logger.warning("browser driver health probe failed", exc_info=True)
            return False
    try:
        handles = [playwright.chromium, playwright.firefox, playwright.webkit]
    except Exception:
        return False
    for handle in handles:
        handle_hook = getattr(handle, "is_connected", None)
        if callable(handle_hook):
            try:
                return bool(handle_hook())
            except Exception:
                logger.warning(
                    "browser handle health probe failed", exc_info=True,
                )
                return False
    # No hook anywhere: assume alive. Killing a healthy driver would
    # be worse than serving one unverifiable connection -- the actual
    # spawn/context calls will surface a real failure if the driver
    # is dead, and the session layer heals from that.
    return True


def pid_is_alive(pid: int) -> bool:
    """Whether an OS process id still exists.

    POSIX: signal 0 probes existence without sending a signal. On
    Windows the check is a read-only ``OpenProcess`` probe and reports
    "unknown" as True only when the handle is confirmed -- failing
    open means the verdict is unknowable, never that the process
    died. The pool's heal log uses this to tell an externally killed
    driver apart from an in-process connection failure.

    Windows is branched BEFORE any signal call on purpose: CPython's
    ``os.kill`` there maps signal 0 to ``GenerateConsoleCtrlEvent
    (CTRL_C_EVENT)`` -- a Ctrl-C broadcast to every process on the
    caller's console, not an existence probe -- and any other signal
    value to ``TerminateProcess``. Running the POSIX probe first would
    broadcast into whatever console the caller shares (the server and
    its agent shells do), so the probe must never go near ``os.kill``
    on this platform. See ``docs/windows-os-kill-pitfall.md``.
    """
    if sys.platform == "win32":
        return _windows_pid_alive(pid)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        # The process exists; we just may not signal it.
        return True
    except OSError:
        logger.debug("pid liveness probe failed for pid=%s", pid, exc_info=True)
        return False
    return True


def _windows_pid_alive(pid: int) -> bool:
    """Windows pid liveness via OpenProcess; unknown stays unknown."""
    try:
        import ctypes
        from ctypes import wintypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = kernel32.OpenProcess(
            PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            err = ctypes.get_last_error()
            if err == 87:  # ERROR_INVALID_PARAMETER
                # The pid no longer exists. OpenProcess rejects dead
                # pids with 87 even when the caller has every right
                # to query live ones, so 87 is an unambiguous "gone".
                logger.debug("pid liveness: pid=%s does not exist", pid)
                return False
            # Any other open failure cannot distinguish "gone" from
            # "no rights"; assume alive so the verdict never claims
            # an external kill that cannot be confirmed.
            logger.debug(
                "OpenProcess failed for pid=%s (error %s)", pid, err,
            )
            return True
        try:
            exit_code = wintypes.DWORD()
            if kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return exit_code.value == STILL_ACTIVE
            return True
        finally:
            kernel32.CloseHandle(handle)
    except Exception:
        logger.debug(
            "windows pid liveness probe failed for pid=%s", pid,
            exc_info=True,
        )
        return True


def process_alive(proc: Any) -> bool:
    """Whether a pooled process handle reports itself still alive.

    Playwright's Chromium handle exposes ``is_connected()``; handles
    without such a hook (fakes, older shapes) are assumed alive — the
    hook is advisory, never a requirement.
    """
    probe = getattr(proc, "is_connected", None)
    if probe is None:
        return True
    try:
        return bool(probe())
    except Exception:
        logger.warning("browser process health probe failed", exc_info=True)
        return False

#: Exception class names (compared case-insensitively) that mean the
#: Playwright connection is gone. Matched against every class in the
#: exception's MRO, so subclasses of the family are recognised too.
_DEAD_CLASS_NAMES = frozenset({
    "targetclosederror",
    "connectionclosederror",
    "connectionclosed",
})

#: Message substrings that mean the same thing when the class name is
#: not recognisable (older Playwright versions, proxied errors).
_DEAD_MESSAGE_MARKERS = (  # noqa: RUF001
    "playwright connection closed",
    "browser has been closed",
    "target closed",
    "target page, context or browser has been closed",
    "connection closed",
)


def is_connection_dead_error(exc: BaseException | None) -> bool:
    """True when ``exc`` says the browser connection/process died."""
    if exc is None:
        return False
    for cls in type(exc).__mro__:
        if cls.__name__.lower() in _DEAD_CLASS_NAMES:
            return True
    try:
        message = str(exc).lower()
    except Exception:  # a hostile __str__ is not a dead connection
        return False
    return any(marker in message for marker in _DEAD_MESSAGE_MARKERS)

