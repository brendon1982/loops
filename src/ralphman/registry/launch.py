#!/usr/bin/env python3
"""Instance supervision: launching, status, and stopping workspace servers.

The control plane launches one ``server.py`` process per workspace from
a registry entry. The launch command is the entry's declared template
when it carries one; otherwise it is derived from the entry's final
layout: the server script comes from the entry's dist location (else
the control plane's own checkout — the platform code lives here), the
workspace directory is the ``--root`` target, and the data location is
the ``--data-dir`` target.
Each instance is launched detached (its own process group on Windows,
``CREATE_NEW_PROCESS_GROUP``) so killing the control plane cannot orphan
the instance trees and stopping one instance cannot signal its siblings
(the Windows ``os.kill`` console-broadcast pitfall, see
``docs/windows-os-kill-pitfall.md`` and ``docs/workspace-isolation.md``).

Liveness is the house-standard read-only probe (``pid_is_alive``), never
a signal-0 ``os.kill`` on a Windows-reachable path.

Every launch appends to a launcher log in the control plane's data dir
(``<instance>-launch.log``) using the ``ralphman-launch.log`` evidence
taxonomy: a launch line with no matching exit line is the signature of
a hard external kill; a clean stop shows the stop request plus the exit
line. ``server.py``'s own console output is appended verbatim between
them.

The process-spawn boundary is injected: tests pass a fake spawner
returning a fake process and never boot a real server.
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
import time

logger = logging.getLogger(__name__)

from ralphman.shared.clock import RealClock

from ralphman.browser.connhealth import pid_is_alive

#: Grace period (seconds) between the graceful stop request and the
#: fallback process kill.
STOP_GRACE_SECONDS = 10.0

#: How often (seconds) the graceful-stop waiter checks for process exit.
_STOP_POLL_SECONDS = 0.1

#: Launcher log file name pattern inside the control plane's data dir.
LAUNCH_LOG_TEMPLATE = "%s-launch.log"

#: Optional environment override for the interpreter that launches
#: workspace servers (parity with the C# plane's resolution order).
PYTHON_ENV_OVERRIDE = "RALPHMAN_PYTHON"


def resolve_python_interpreter() -> str:
    """The interpreter that launches workspace servers.

    The derived command must spawn the REAL interpreter, never the
    bare ``python`` PATH name: on a machine whose PATH ``python`` is a
    launcher stub (e.g. the Microsoft Store / Python Manager stub),
    the stub forks into a different process that then exits, so the
    pid the plane tracks is a dead stub while the server runs under a
    pid the plane never saw. Resolution order:

    1. ``RALPHMAN_PYTHON`` when set and the file exists (the escape
       hatch — the first step of both planes' orders);
    2. a real interpreter from this plane's own install context:
       ``sys.executable`` when it is a real file (this plane's own
       interpreter — it can serve its workspaces). The C# plane's
       middle step is the analogous discovery, looking for the dist
       layout's venv python relative to the host executable;
    3. ``"python"`` as the last resort, keeping the old behavior when
       neither resolves.
    """
    override = os.environ.get(PYTHON_ENV_OVERRIDE, "").strip()
    if override and os.path.isfile(override):
        return override
    if sys.executable and os.path.isfile(sys.executable):
        return sys.executable
    return "python"


def _timestamp() -> str:
    """Current wall-clock time formatted for launcher log lines."""
    return time.strftime("%Y-%m-%d %H:%M:%S")


def derive_launch_command(entry: dict, control_plane_base: str = None) -> list:
    """Derive the argv that launches one workspace server from its entry.

    The command template the entry declares (``launch_command``, a
    space-separated token string, split with shlex POSIX rules) wins
    when set. Template entries deliberately fall back: the derived
    flags below (including ``--control-plane-url``) are NOT appended
    on top of a template. Empty (the default for entries created
    before the field existed) falls back to the derived final-layout
    command:
    ``<resolved interpreter> <server.py> --root <workspace directory>
    --data-dir <data location> --port <port>`` (see
    :func:`resolve_python_interpreter`: the real interpreter, never
    the bare ``python`` stub). The server script comes from the entry's
    dist location when set, else from the control plane's own checkout
    (the directory holding ``server.py``).

    ``control_plane_base`` is the base of the control plane's bound
    address (e.g. ``http://127.0.0.1:8100``); when set, the derived
    command also passes ``--control-plane-url`` pointing at this
    entry's registry record (``<base>/api/workspaces/<entry-id>``).
    When unavailable the flag is omitted (graceful).

    The derived command deliberately does NOT pass ``--instance``: the
    instance flag suffixes the data-dir filenames (settings/chats/board/
    log), and each workspace owns one data location whose files carry
    the default unsuffixed names — injecting the entry name would make
    the launched server look for ``settings-<name>.json`` & co. and boot
    into an empty state. The flag stays on ``server.py`` for manual and
    testing use; an entry that genuinely wants a named instance declares
    it through its ``launch_command`` template.
    """
    declared = (entry.get("launch_command") or "").strip()
    if declared:
        import shlex
        return shlex.split(declared)
    server_py = os.path.join(default_server_root(entry), "server.py")
    argv = [
        resolve_python_interpreter(), server_py,
        "--root", entry["workspace_directory"],
        "--data-dir", entry["data_dir"],
        "--port", str(entry["port"]),
    ]
    base = (control_plane_base or "").strip().rstrip("/")
    if base:
        argv += ["--control-plane-url",
                 "%s/api/workspaces/%s" % (base, entry["id"])]
    return argv


def default_server_root(entry: dict) -> str:
    """The directory holding the server.py used when nothing is declared.

    The entry's dist location when set (the distribution artifact's
    ``src/ralphman/`` directory), else the control plane's own checkout:
    under the src layout the server package lives at ``src/ralphman/``,
    two levels up from this module's directory (``src/ralphman/
    registry/``).
    """
    dist_dir = (entry.get("dist_dir") or "").strip()
    if dist_dir:
        return dist_dir
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def build_launch_command(entry: dict, control_plane_base: str = None) -> list:
    """Build the argv that launches one workspace server (see above)."""
    return derive_launch_command(entry, control_plane_base)


def spawn_detached(argv: list) -> subprocess.Popen:
    """Spawn one detached instance process; returns the Popen.

    Windows: ``CREATE_NEW_PROCESS_GROUP`` gives the instance its own
    process group, so a console Ctrl-C broadcast from the control
    plane (or a sibling workspace) cannot reach it, and stopping it
    cannot broadcast to siblings. POSIX: ``start_new_session`` puts
    the instance in its own session/process group.
    """
    kwargs = {}
    if os.name == "nt":
        kwargs["creationflags"] = (
            subprocess.CREATE_NEW_PROCESS_GROUP)
    else:
        kwargs["start_new_session"] = True
    return subprocess.Popen(argv, **kwargs)


class _FakeProcBridge:
    """Bridges a fake process object to the process surface the manager needs.

    A fake spawner returns an object exposing ``pid`` and ``wait()``
    (the ``subprocess.Popen`` surface the manager actually uses). This
    adapter adds the graceful-stop methods only when the fake process
    does not provide them, so fakes stay minimal.
    """

    def __init__(self, proc):
        self._proc = proc
        self.pid = getattr(proc, "pid", None)

    def poll(self):
        poll = getattr(self._proc, "poll", None)
        if poll is not None:
            return poll()
        return None  # no exit surface: treat as "not yet reaped"

    def wait(self, timeout=None):
        return self._proc.wait(timeout=timeout)

    def terminate(self):
        term = getattr(self._proc, "terminate", None)
        if term is not None:
            return term()
        logger.debug("fake process has no terminate(); ignoring")

    def kill(self):
        kill = getattr(self._proc, "kill", None)
        if kill is not None:
            return kill()
        logger.debug("fake process has no kill(); ignoring")


class LaunchManager:
    """Launches, supervises, and stops one server process per workspace.

    ``spawner`` is the injectable process-spawn boundary: a callable
    ``spawner(argv) -> proc`` where ``proc`` exposes ``pid`` and
    ``wait()`` (plus optional ``terminate``/``kill``/``poll``). Tests
    inject fakes and never boot a real server; production uses
    :func:`spawn_detached`. ``clock`` and ``sleeper`` are the
    time-seam injection points used by tests.

    The manager holds no persistent state of its own: running-ness is
    derived from the pid liveness probe, so a control-plane restart
    correctly reports externally-started instances as "not managed"
    rather than adopting them.
    """

    def __init__(self, spawner=None, clock=None, sleeper=None,
                 control_plane_host=None, control_plane_port=None):
        self._spawner = spawner if spawner is not None else spawn_detached
        self._clock = clock if clock is not None else RealClock()
        self._sleeper = sleeper if sleeper is not None else time.sleep
        # The control plane's own bound address: the base of every
        # launched instance's ``--control-plane-url``. Both halves
        # must be set for the URL to exist; otherwise the flag is
        # omitted. Set via the constructor or attribute assignment
        # (mirrors how control_plane.py stashes bound_host/bound_port
        # on its server object).
        self.control_plane_host = control_plane_host
        self.control_plane_port = control_plane_port
        # Reentrant: the public methods call ``status()`` while already
        # holding this lock, and ``status()`` re-acquires it. A plain
        # Lock would deadlock on that nested acquisition.
        self._lock = threading.RLock()
        # entry_id -> subprocess.Popen-like process object (started,
        # not necessarily alive; liveness is always re-probed).
        self._procs = {}

    # -- public surface -----------------------------------------------------

    def launch(self, entry: dict) -> dict:
        """Launch the instance for one registry entry; returns its status.

        Raises ``RuntimeError`` if the spawn itself fails (the error
        message is recorded as the instance's last error by the caller
        layer). Refuses to double-launch an instance that is already
        running.
        """
        with self._lock:
            running = self._running_proc(entry["id"])
            if running is not None:
                raise RuntimeError(
                    "Instance %r is already running (pid %s)."
                    % (entry["name"], running.pid))
            argv = build_launch_command(entry, self._control_plane_base())
            self._write_launch_log(entry, argv)
            proc = self._spawner(argv)
            self._procs[entry["id"]] = proc
            self._write_launch_log(
                entry, ["pid=%s" % getattr(proc, "pid", "?")])
        return self.status(entry)

    def stop(self, entry: dict, grace_seconds: float = STOP_GRACE_SECONDS) -> dict:
        """Stop the instance for one registry entry; returns its status.

        Graceful first (``terminate``), process kill only as fallback
        after the grace period. A no-op when the instance is not
        running. ``server.py`` treats SIGTERM (POSIX) and Ctrl-C as
        clean shutdowns, so the graceful request is the clean-shutdown
        signal on both platforms. Once the process is gone the exit
        line is appended to the launcher log, completing the
        launch/exit evidence pair.
        """
        with self._lock:
            proc = self._running_proc(entry["id"])
            if proc is None:
                self._procs.pop(entry["id"], None)
                return self.status(entry)
            pid = proc.pid
            self._write_stop_log(entry, pid)
            self._graceful_stop(proc, pid, grace_seconds)
            self.write_exit_log(entry, getattr(proc, "returncode", None))
            self._procs.pop(entry["id"], None)
        return self.status(entry)

    def status(self, entry: dict) -> dict:
        """Return one instance's status dict (running/stopped/port/last error).

        ``running`` reflects the pid liveness probe; ``managed`` says
        whether THIS control plane launched (or still holds a handle
        for) the instance — an externally started server on the entry's
        port is never adopted.
        """
        with self._lock:
            proc = self._running_proc(entry["id"])
            managed = proc is not None
            pid = proc.pid if proc is not None else None
            # A managed process without a usable pid cannot be probed;
            # report it as stopped rather than probing with None.
            running = bool(managed and pid is not None
                           and pid_is_alive(pid))
            if not running:
                self._procs.pop(entry["id"], None)
        return {
            "workspace_id": entry["id"],
            "name": entry["name"],
            "status": "running" if running else "stopped",
            "managed": managed and running,
            "pid": pid if running else None,
            "port": entry["port"],
            "last_error": None,
        }

    def statuses(self, entries: list) -> list:
        """Return the status of every supplied registry entry."""
        return [self.status(entry) for entry in entries]

    def is_running(self, entry_id: str) -> bool:
        """Whether the entry's instance is running (delete-refusal probe).

        Only instances this control plane launched can be reported as
        running: the delete refusal guards "do not forget a workspace
        this control plane is serving", not externally started servers.
        """
        with self._lock:
            proc = self._running_proc(entry_id)
            if proc is None:
                return False
            if proc.pid is None:
                return False
            alive = pid_is_alive(proc.pid)
            if not alive:
                self._procs.pop(entry_id, None)
            return alive

    def shutdown(self, entries: list = None) -> None:
        """Stop every running managed instance (control-plane teardown).

        ``entries`` are the registry entries to stop (the manager does
        not enumerate the registry itself); the stop is a no-op for
        entries whose instance is not running.
        """
        for entry in entries or []:
            try:
                self.stop(entry)
            except Exception:  # noqa: BLE001 - teardown must always finish
                logger.warning("stopping instance %s during shutdown "
                               "failed", entry.get("name", "?"),
                               exc_info=True)

    # -- internals ----------------------------------------------------------

    def _control_plane_base(self):
        """The control plane's URL base for ``--control-plane-url``, or None."""
        host = self.control_plane_host
        port = self.control_plane_port
        if host is None or port is None:
            return None
        return "http://%s:%s" % (host, port)

    def _running_proc(self, entry_id: str):
        """The live process for one entry (caller holds the lock); or None.

        Reaps dead handles as a side effect: a process the liveness
        probe reports gone is dropped from the managed set.
        """
        proc = self._procs.get(entry_id)
        if proc is None:
            return None
        pid = getattr(proc, "pid", None)
        if pid is None:
            # No usable pid: the handle is useless for supervision.
            self._procs.pop(entry_id, None)
            return None
        if not pid_is_alive(pid):
            logger.debug("instance %s (pid=%s) died externally; reaping",
                         entry_id, pid)
            self._procs.pop(entry_id, None)
            return None
        return proc

    def _graceful_stop(self, proc, pid, grace_seconds: float) -> None:
        """Ask the process to stop, wait out the grace period, then kill."""
        try:
            proc.terminate()
        except Exception:  # noqa: BLE001 - fallback to kill below
            logger.warning("graceful stop request failed for pid=%s",
                           pid, exc_info=True)
        deadline = self._clock.monotonic() + grace_seconds
        while True:
            exited = False
            try:
                proc.wait(timeout=_STOP_POLL_SECONDS)
                exited = True
            except subprocess.TimeoutExpired:
                exited = False
            except Exception:  # noqa: BLE001 - fake without timeout support
                exited = self._poll_says_exited(proc)
            if exited or self._clock.monotonic() >= deadline:
                break
            self._sleeper(_STOP_POLL_SECONDS)
        if not self._process_exited(proc):
            logger.warning("instance pid=%s did not stop within %.1fs; "
                           "killing", pid, grace_seconds)
            try:
                proc.kill()
                proc.wait(timeout=_STOP_POLL_SECONDS)
            except Exception:  # noqa: BLE001 - kill is best-effort
                logger.warning("fallback kill failed for pid=%s",
                               pid, exc_info=True)

    def _poll_says_exited(self, proc) -> bool:
        """Whether a ``poll``-only fake process reports exit."""
        try:
            return proc.poll() is not None
        except Exception:  # noqa: BLE001 - no exit surface at all
            return False

    def _process_exited(self, proc) -> bool:
        """Whether the process has exited (poll, or liveness as fallback)."""
        try:
            if proc.poll() is not None:
                return True
        except Exception:  # noqa: BLE001 - fake without poll
            pass
        return not pid_is_alive(getattr(proc, "pid", -1))

    # -- launcher log --------------------------------------------------------

    def _launch_log_path(self, entry: dict) -> str:
        """The launcher log path for one entry (inside the data dir)."""
        import ralphman.paths as paths
        return os.path.join(
            paths.DATA_DIR, LAUNCH_LOG_TEMPLATE % entry["name"])

    def _append_log(self, entry: dict, message: str) -> None:
        """Append one timestamped line to the entry's launcher log.

        Best-effort by design: a launcher log that cannot be written
        must never take down a launch or stop, but the failure is
        logged so the loss is diagnosable.
        """
        try:
            path = self._launch_log_path(entry)
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            with open(path, "a", encoding="utf-8") as fh:
                fh.write("[%s] %s\n" % (_timestamp(), message))
        except OSError:
            logger.debug("launcher log write failed for %s",
                         entry["name"], exc_info=True)

    def _write_launch_log(self, entry: dict, argv: list) -> None:
        self._append_log(entry, "launching: %s" % " ".join(argv))

    def _write_stop_log(self, entry: dict, pid) -> None:
        self._append_log(entry, "stop requested (pid=%s)" % pid)

    def write_exit_log(self, entry: dict, returncode) -> None:
        """Record the instance's exit code (used by the wrapper caller)."""
        self._append_log(entry, "server exited with code %s" % returncode)
