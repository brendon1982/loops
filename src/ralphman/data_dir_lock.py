#!/usr/bin/env python3
"""Hard single-writer lock for a RalphMan data directory.

Only one server may operate on a given ``DATA_DIR`` at a time: the
board database, chat catalogue, goal databases and the server log must
never see two writers. This module owns the exclusive lock that
enforces that rule. (Browser screenshot artifacts are not among these
concerns: they live under the OS temp directory, outside the data dir.)

Mechanism
---------
Two small files live inside the data directory:

* ``server.lock`` — the mutual-exclusion primitive. An OS-level
  advisory lock (``LockFileEx`` on Windows, ``fcntl.flock`` on POSIX)
  is taken over the whole file; its contents are never used. The lock
  is enforced by the operating system and dies with the owning
  process — even when it is killed — so a crashed holder can never
  leave the data directory permanently un-bootable.
* ``server.pid`` — metadata only: the owning PID and start time.
  A contended start reads it to print an actionable refusal message
  (which path is locked, who holds it, how to point the new server
  elsewhere) and to decide whether the holder is verifiably dead.

Keeping the stamp outside the locked file matters: on Windows an OS
byte-range lock denies *all* access (including reads) to the locked
region while a holder is alive, so a contended start could not read
the holder's PID through the lock file itself.

A contended start only takes over when the stamped holder PID is
verifiably dead (the injected liveness probe says the process is
gone); the takeover is logged at warning level and the stamp is
replaced. A live holder is never stolen from.

PID liveness is injected (``pid_alive_fn``) so tests exercise the
takeover path with a fake callable instead of killing real processes.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import datetime
import json
import logging
import os

logger = logging.getLogger("ralphman.data_dir_lock")

#: Name of the OS lock file inside the data directory (contents unused).
LOCK_FILE_NAME = "server.lock"

#: Name of the pid-stamp metadata file inside the data directory.
STAMP_FILE_NAME = "server.pid"


def _now_iso() -> str:
    """Wall-clock ISO timestamp for the stamp's ``started`` field.

    Indirection only: the stamp records a human-readable wall-clock
    string (display metadata, never compared against a monotonic
    reading), so no injectable clock seam is required.
    """
    return datetime.datetime.now().isoformat(timespec="seconds")


class DataDirLockedError(RuntimeError):
    """Raised when another (verifiably live) server owns the data dir.

    ``message`` is the actionable text printed to the user: which path
    is locked, which PID holds it since when, and how to point the new
    server elsewhere (``--data-dir <other path>`` or ``--instance
    <name>``).
    """


# --------------------------------------------------------------------------
# PID liveness
# --------------------------------------------------------------------------

def _pid_alive_windows(pid: int) -> bool:
    """True when ``pid`` exists: OpenProcess + GetExitCodeProcess.

    ``GetExitCodeProcess`` reports ``STILL_ACTIVE`` (259) while the
    process runs; any other value (or a failed handle) means the PID is
    gone or was never ours to query (e.g. a process we lack rights to
    open — treated as alive so it is never stolen from).
    """
    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL,
                                     wintypes.DWORD)
    kernel32.GetExitCodeProcess.restype = wintypes.BOOL
    kernel32.GetExitCodeProcess.argtypes = (wintypes.HANDLE,
                                            ctypes.POINTER(wintypes.DWORD))
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)

    STILL_ACTIVE = 259
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False,
                                  int(pid))
    if not handle:
        # A rights problem (e.g. opening the self PID) may fail; retry
        # as the current process, which we can always open.
        if int(pid) == os.getpid():
            handle = kernel32.GetCurrentProcess()
            if handle:
                exit_code = wintypes.DWORD()
                if kernel32.GetExitCodeProcess(handle,
                                               ctypes.byref(exit_code)):
                    return exit_code.value == STILL_ACTIVE
        # Cannot open the PID at all: assume alive so a live holder is
        # never stolen from on a rights problem.
        return True
    try:
        exit_code = wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
            return True
        return exit_code.value == STILL_ACTIVE
    finally:
        kernel32.CloseHandle(handle)


def _pid_alive_posix(pid: int) -> bool:
    """True when ``pid`` exists: the signal-0 probe.

    ``os.kill(pid, 0)`` performs the permission check without sending
    a signal: ``PermissionError`` means the process exists but belongs
    to someone else (alive), ``ProcessLookupError`` means it does not.
    """
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


#: The default liveness probe: the platform's process-existence check.
pid_alive_fn = (_pid_alive_windows if os.name == "nt" else _pid_alive_posix)


# --------------------------------------------------------------------------
# OS-level exclusive lock
# --------------------------------------------------------------------------

def _try_os_lock_windows(handle: int) -> bool:
    """Non-blocking LockFileEx over the whole lock file.

    A Python file-descriptor int is *not* a Windows handle (MS CRT
    mapping), so the descriptor is duplicated into a real handle via
    ``_get_osfhandle`` first. The duplicated handle is owned by the
    file object and closed with it (the OS drops the lock then).
    """
    import _overlapped  # CPython's internal overlapped wrapper
    import msvcrt

    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    kernel32.LockFileEx.restype = wintypes.BOOL
    # The overlapped struct is passed as a raw pointer: CPython's
    # _overlapped.Overlapped exposes its buffer address, and the
    # c_void_p argtype accepts it where a typed POINTER would not.
    kernel32.LockFileEx.argtypes = (wintypes.HANDLE, wintypes.DWORD,
                                    wintypes.DWORD, wintypes.DWORD,
                                    wintypes.DWORD, ctypes.c_void_p)
    LOCKFILE_FAIL_IMMEDIATELY = 0x0001
    LOCKFILE_EXCLUSIVE_LOCK = 0x0002
    win_handle = msvcrt.get_osfhandle(handle)
    overlapped = _overlapped.Overlapped(0)
    # Windows cannot lock a zero-length file region: the EOF lock byte
    # only exists once the file has content. A holder that created the
    # (empty) lock file and died before writing anything would leave
    # every later start locked out forever, so the file is sized up
    # here, before the lock attempt. Contents are never used.
    try:
        os.ftruncate(handle, 1)
    except OSError:
        logger.debug("lock file %s not resizable", handle, exc_info=True)
    return bool(kernel32.LockFileEx(
        win_handle, LOCKFILE_EXCLUSIVE_LOCK | LOCKFILE_FAIL_IMMEDIATELY,
        0, 0, 0xFFFFFFFF, overlapped.address))


def _try_os_lock_posix(fd: int) -> bool:
    """Non-blocking exclusive flock over the lock file."""
    import fcntl

    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def _try_os_lock(path: str):
    """Attempt the OS lock; return an open file object or None.

    On success the returned file object keeps the lock for as long as
    it stays open (closing it releases the lock); on contention None is
    returned. A missing lock file is created; its contents are never
    used, so it is opened with no read/write semantics of its own.
    """
    handle = os.open(path, os.O_RDWR | os.O_CREAT, 0o666)
    # POSIX can lock empty files, but sizing the lock file costs
    # nothing and keeps the two platforms identical.
    try:
        os.ftruncate(handle, 1)
    except OSError:
        logger.debug("lock file %s not resizable", path, exc_info=True)
    try:
        if os.name == "nt":
            acquired = _try_os_lock_windows(handle)
        else:
            acquired = _try_os_lock_posix(handle)
    except Exception:
        # The platform lock call itself failed unexpectedly: log and
        # fall back to contention (never run two servers on a guess).
        logger.debug("OS lock probe failed for %s", path, exc_info=True)
        acquired = False
    if not acquired:
        os.close(handle)
        return None
    return os.fdopen(handle, "r+b")


def _release_os_lock(file_obj) -> None:
    """Release the OS lock by closing the lock file handle.

    Best-effort: the OS drops the lock when the process dies anyway;
    a failed close here must never break shutdown.
    """
    try:
        file_obj.close()
    except Exception:  # noqa: BLE001 - release is best-effort
        logger.debug("lock release failed", exc_info=True)


# --------------------------------------------------------------------------
# Stamp file (metadata)
# --------------------------------------------------------------------------

def _read_stamp(stamp_path: str):
    """Return the stamp dict from ``stamp_path``, or None.

    A missing, unreadable or malformed stamp yields None: the file is
    metadata, so nothing here may raise into the startup path.
    """
    try:
        with open(stamp_path, encoding="utf-8") as file_obj:
            data = json.load(file_obj)
        if isinstance(data, dict) and isinstance(data.get("pid"), int):
            return data
    except FileNotFoundError:
        return None
    except Exception:  # noqa: BLE001 - corrupt metadata is not fatal
        logger.debug("unreadable pid stamp at %s", stamp_path, exc_info=True)
    return None


def _write_stamp(stamp_path: str, pid: int) -> dict:
    """Write the owning PID / start time into the stamp file.

    Best-effort: the OS lock is the real mutual-exclusion primitive;
    the stamp only carries display metadata, so a failed stamp write
    never breaks the acquired state.
    """
    stamp = {"pid": int(pid),
             "started": _now_iso()}
    try:
        with open(stamp_path, "w", encoding="utf-8") as file_obj:
            json.dump(stamp, file_obj)
    except OSError:
        logger.debug("failed to write pid stamp at %s", stamp_path,
                     exc_info=True)
    return stamp


def _takeover_message(path: str, stamp) -> str:
    """Actionable refusal text for a contended start."""
    holder = "unknown holder"
    since = ""
    if stamp is not None:
        holder = "PID %d" % stamp["pid"]
        if stamp.get("started"):
            since = " since %s" % stamp["started"]
    return (
        "Data directory is already in use: %s\n"
        "  Locked by %s%s (that server process is still running).\n"
        "  Start this server against a different data directory, e.g.:\n"
        "    --data-dir <other path>\n"
        "  or run a named instance, e.g.:\n"
        "    --instance <name>\n"
        % (path, holder, since))


# --------------------------------------------------------------------------
# Public API
# --------------------------------------------------------------------------

def acquire_data_dir_lock(data_dir: str = None, *,
                          pid: int = None,
                          pid_alive_fn=None,
                          lock_fn=None):
    """Acquire the exclusive lock for ``data_dir`` for this process.

    Creates the directory if needed, then takes the OS-enforced lock
    on ``<data_dir>/server.lock`` and stamps ``<data_dir>/server.pid``
    with the owning PID and start time. The lock is held until
    :func:`release_data_dir_lock` is called (or the process dies, at
    which point the OS drops it).

    On contention:
    * if the recorded holder PID is verifiably dead (the injected
      ``pid_alive_fn`` probe says no such process exists), the takeover
      is logged at warning level and the stamp is replaced;
    * otherwise :class:`DataDirLockedError` is raised with the
      actionable refusal message.

    ``pid``, ``pid_alive_fn`` and ``lock_fn`` are test seams;
    production callers pass nothing (this process's PID, the platform
    liveness probe, the real OS lock attempt). ``lock_fn`` takes the
    lock file path and returns an open file object holding the lock,
    or None on contention.
    """
    if pid is None:
        pid = os.getpid()
    if pid_alive_fn is None:
        pid_alive_fn = globals()["pid_alive_fn"]
    if lock_fn is None:
        lock_fn = _try_os_lock

    if data_dir:
        data_dir = os.path.abspath(data_dir)
    else:
        # Late import: paths.configure() relocates paths.DATA_DIR, and
        # the lock must honour the configured target.
        import ralphman.paths as paths
        data_dir = paths.DATA_DIR
    os.makedirs(data_dir, exist_ok=True)
    lock_path = os.path.join(data_dir, LOCK_FILE_NAME)
    stamp_path = os.path.join(data_dir, STAMP_FILE_NAME)

    file_obj = lock_fn(lock_path)
    if file_obj is not None:
        # The OS granted the lock: no live server holds this data dir
        # (a crashed holder's descriptor died with it), so the stamp is
        # simply replaced.
        stamp = _write_stamp(stamp_path, pid)
        logger.debug("acquired data dir lock %s (pid=%d)", lock_path, pid)
        return _Lock(file_obj, lock_path, stamp)

    # Contention: consult the stamp (plain metadata read, never the
    # locked file itself — on Windows the lock denies even reads).
    stamp = _read_stamp(stamp_path)
    holder_pid = stamp["pid"] if stamp is not None else None
    if holder_pid is not None and not pid_alive_fn(holder_pid):
        logger.warning(
            "taking over stale data dir lock %s (holder PID %d is dead)",
            lock_path, holder_pid)
        file_obj = lock_fn(lock_path)
        if file_obj is not None:
            stamp = _write_stamp(stamp_path, pid)
            return _Lock(file_obj, lock_path, stamp)
        # A concurrent starter just took the lock: fall through to the
        # refusal below rather than racing them for the lock.
    raise DataDirLockedError(_takeover_message(lock_path, stamp))


def release_data_dir_lock(lock) -> None:
    """Release a lock returned by :func:`acquire_data_dir_lock`.

    Idempotent and best-effort: releasing twice, or releasing a lock
    that is already gone, is never an error.
    """
    if lock is None:
        return
    lock.release()


class _Lock:
    """Handle for an acquired data-dir lock; release is idempotent."""

    def __init__(self, file_obj, path: str, stamp: dict):
        self._file_obj = file_obj
        self.path = path
        self.stamp = stamp
        self._released = False

    @property
    def released(self) -> bool:
        return self._released

    def release(self) -> None:
        if self._released:
            return
        self._released = True
        _release_os_lock(self._file_obj)
        logger.debug("released data dir lock %s", self.path)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.release()
        return False
