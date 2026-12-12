"""Feeder process management.

Section extracted from ``server.py``: pid-file
helpers, feeder start/stop/running, loop stop/running, and the
process-level shutdown helpers. Path constants are read through
``paths`` (attribute access, so ``configure()`` is always honoured).
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time

import paths
import turns as turn_manager_module

_feeder_lock = threading.Lock()
_feeder_process = None                       # subprocess.Popen or None

# Guards shutdown_all() so it runs its work exactly once, no matter how
# many paths reach it (signal handler, finally block, atexit backstop).
_shutdown_lock = threading.Lock()
_shutdown_done = False

#: Bounded consumer-drain budget (seconds): every background
#: consumer (pipeline consumer, watch dispatcher, chat consumer,
#: coordinator housekeeping) gets a bounded join; a consumer still
#: alive after the budget is abandoned (logged by its own ``stop()``)
#: instead of blocking shutdown forever.
CONSUMER_DRAIN_TIMEOUT = 5.0


def feeder_running() -> bool:
    """True if the feeder process is alive (tracked in-process or via pid file)."""
    global _feeder_process
    with _feeder_lock:
        if _feeder_process is not None:
            if _feeder_process.poll() is None:
                return True
            _feeder_process = None
    pid = _read_pid()
    if pid is None:
        return False
    if _pid_alive(pid):
        return True
    _clear_pid()
    return False


def feeder_start() -> tuple[bool, str]:
    """Start the feeder as a detached background process. Returns (ok, message)."""
    global _feeder_process
    with _feeder_lock:
        if _feeder_process is not None and _feeder_process.poll() is None:
            return False, "Feeder is already running."
        if _read_pid() is not None and _pid_alive(_read_pid()):
            return False, "Feeder is already running."
        if not os.path.isfile(paths.FEEDER_SCRIPT):
            return False, "Feeder script not found: %s" % paths.FEEDER_SCRIPT
        creationflags = 0
        if os.name == "nt":
            creationflags = subprocess.CREATE_NEW_PROCESS_GROUP
        log_file = open(paths.FEEDER_LOG, "a", encoding="utf-8")
        env = dict(os.environ)
        env["PYTHONUNBUFFERED"] = "1"
        try:
            feeder_command = [sys.executable, "-u", paths.FEEDER_SCRIPT,
                              "--workspace", paths.ROOT_DIR]
            if paths.INSTANCE:
                feeder_command += ["--instance", paths.INSTANCE]
            proc = subprocess.Popen(
                feeder_command,
                cwd=paths.ROOT_DIR,
                stdout=log_file,
                stderr=subprocess.STDOUT,
                creationflags=creationflags,
                env=env,
            )
        except OSError as exc:
            log_file.close()
            return False, "Failed to start feeder: %s" % exc
        _feeder_process = proc
        _write_pid(proc.pid)
        _write_loop_pid(proc.pid)
    return True, "Feeder started (pid %d)." % proc.pid


def feeder_stop() -> tuple[bool, str]:
    """Stop the feeder process (and any loop it started). Returns (ok, message)."""
    global _feeder_process
    with _feeder_lock:
        proc = _feeder_process
        _feeder_process = None
    pid = _read_pid()
    loop_pid = _read_loop_pid()
    if proc is not None and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        _clear_pid()
        _clear_loop_pid()
        return True, "Feeder stopped."
    if pid is not None and _pid_alive(pid):
        _terminate_pid(pid)
        _clear_pid()
        _clear_loop_pid()
        return True, "Feeder stopped (pid %d)." % pid
    _clear_pid()
    if loop_pid is not None:
        # The feeder is gone but a loop it started may still be running;
        # stopping the feeder must stop the loop too.
        if _pid_alive(loop_pid):
            _terminate_pid(loop_pid)
        _clear_loop_pid()
        return True, "Feeder stopped (loop pid %d stopped)." % loop_pid
    return False, "Feeder is not running."


def _pid_alive(pid: int) -> bool:
    if os.name == "nt":
        try:
            result = subprocess.run(
                ["tasklist", "/FI", "PID eq %d" % pid, "/NH"],
                capture_output=True, timeout=10,
            )
            # tasklist output may contain stray non-UTF-8 bytes (e.g. the
            # memory-usage column), so decode leniently.
            out = result.stdout or b""
            text = out.decode("utf-8", errors="replace")
            return str(pid) in text
        except (OSError, subprocess.TimeoutExpired):
            return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _terminate_pid(pid: int) -> None:
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                       capture_output=True, timeout=15)
    else:
        try:
            os.kill(pid, 15)
        except OSError:
            pass


def _read_pid():
    try:
        with open(paths.FEEDER_PID_FILE, "r", encoding="utf-8") as fh:
            return int(fh.read().strip())
    except (OSError, ValueError):
        return None


def _write_pid(pid: int) -> None:
    with open(paths.FEEDER_PID_FILE, "w", encoding="utf-8") as fh:
        fh.write(str(pid))


def _clear_pid() -> None:
    try:
        os.remove(paths.FEEDER_PID_FILE)
    except OSError:
        pass


def _read_loop_pid():
    try:
        with open(paths.LOOP_PID_FILE, "r", encoding="utf-8") as fh:
            return int(fh.read().strip())
    except (OSError, ValueError):
        return None


def _write_loop_pid(pid: int) -> None:
    with open(paths.LOOP_PID_FILE, "w", encoding="utf-8") as fh:
        fh.write(str(pid))


def _clear_loop_pid() -> None:
    try:
        os.remove(paths.LOOP_PID_FILE)
    except OSError:
        pass


# (LOOP_PID_FILE is defined in paths.configure().)


def loop_running() -> bool:
    """True if a Ralph loop process is alive (tracked via the loop pid file)."""
    pid = _read_loop_pid()
    if pid is None:
        return False
    if _pid_alive(pid):
        return True
    _clear_loop_pid()
    return False


def stop_loop() -> tuple[bool, str]:
    """Stop any running Ralph loop (feeder and its child processes)."""
    pid = _read_loop_pid()
    if pid is not None and _pid_alive(pid):
        _terminate_pid(pid)
    _clear_loop_pid()
    if pid is not None:
        return True, "Loop stopped (pid %d)." % pid
    return False, "No loop is running."


def stop_feeder_and_loop() -> tuple[bool, str]:
    """Stop the feeder and any loop it started. Returns (ok, message).

    Stopping the feeder also stops any running loop: the loop is a child
    process of the feeder, so it is killed as part of the same shutdown.
    """
    loop_ok, loop_message = stop_loop()
    feeder_ok, feeder_message = feeder_stop()
    if feeder_ok and loop_ok:
        return True, feeder_message + " " + loop_message
    if feeder_ok:
        return True, feeder_message
    if loop_ok:
        return True, loop_message
    return False, "Feeder is not running."


def shutdown_all() -> None:
    """Stop the feeder and any running loop. Used when RalphMan exits.

    Idempotent: safe to call more than once (the signal path, the
    ``finally`` block in ``server.main`` and the ``atexit`` backstop can
    all reach it); only the first call does any work.

    Also stops the in-server scheduler (cancelling any running loop and
    waiting for it, so no tool subprocess is orphaned), cancels every
    running chat turn, tells the SSE handlers to drain and exit, waits
    briefly for the turn workers, and closes the chat store so every
    cached per-chat SQLite connection is released cleanly instead of
    being finalized by garbage collection (which would emit
    ``ResourceWarning: unclosed database``).
    """
    global _shutdown_done
    with _shutdown_lock:
        if _shutdown_done:
            return
        _shutdown_done = True
    _shutdown_all_once()


def _shutdown_all_once() -> None:
    """The actual shutdown work; called at most once by shutdown_all()."""
    # Imported here: scheduler_service and sse import this module, so a
    # top-level import would be circular.
    import board_api
    import scheduler_service
    import sse

    # Stop the liveness watchdog FIRST: it must not revive a consumer
    # while the drain below is deliberately stopping it. The watchdog
    # is a module-level singleton (``paths.consumer_watchdog``); the
    # stop is safe when it was never started.
    if paths.consumer_watchdog is not None:
        paths.consumer_watchdog.stop()

    if paths.scheduler is not None:
        paths.scheduler.stop()
    # Consumer drain: every background consumer is stopped with
    # a bounded join BEFORE the stores close, so no consumer is
    # mid-transaction on board.db or a chat db when the connections
    # close. The coordinator is stopped FIRST: its ``stop()`` sets the
    # cancel event (an in-flight pipeline run is cancelled through the
    # runner's cancel machinery) and the ``shutting_down`` flag (the
    # interrupted run is left ``running`` for the startup
    # recovery). The pipeline consumer is stopped next — its
    # thread calls the coordinator's run_pipeline, so it must not
    # outlive the coordinator it drives — then the watch dispatcher
    # (writes notification pairs into the chat store) and the
    # chat consumer (writes classification renames into the
    # chat store). A consumer that ignores its stop event is abandoned
    # (logged by its own ``stop()``), never waited on forever.
    drain_deadline = time.monotonic() + CONSUMER_DRAIN_TIMEOUT
    if paths.coordinator is not None:
        paths.coordinator.stop(timeout=CONSUMER_DRAIN_TIMEOUT)
    if paths.pipeline_consumer is not None:
        paths.pipeline_consumer.stop(
            timeout=max(0.0, drain_deadline - time.monotonic()))
    if paths.watch_dispatcher is not None:
        paths.watch_dispatcher.stop(
            timeout=max(0.0, drain_deadline - time.monotonic()))
    if paths.chat_consumer is not None:
        paths.chat_consumer.stop(
            timeout=max(0.0, drain_deadline - time.monotonic()))
    if paths.log_exporter is not None:
        paths.log_exporter.stop()
    board_api._stop_card_poller()
    feeder_stop()
    stop_loop()
    # cancel_all() also sets turns.shutdown_event, so every turn worker
    # treats the shutdown like a cancellation and stops at its next check
    # (loop top / between tool calls). The drain stays bounded: if a
    # worker is still alive when the wait expires, ChatStore.close()
    # marks the store closed and any late write raises a clear
    # ChatStoreClosedError that the worker catches and logs - no message
    # can be lost to a write-after-close race.
    turn_manager_module.manager.cancel_all()
    sse.sse_shutdown.set()
    remaining = turn_manager_module.manager.wait_all(timeout=5.0)
    if remaining:
        print("shutdown: %d chat turn worker(s) still running after the "
              "bounded drain; the chat store will reject their late writes."
              % remaining, flush=True)
    if paths.chat_store is not None:
        paths.chat_store.close()
