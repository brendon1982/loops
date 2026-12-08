#!/usr/bin/env python3
"""ralph_feeder - dependency free feeder for Ralph loops.

Monitors a goals folder. When files are present, the alphabetically first
file is moved into the root folder as GOAL.md (overwriting any existing
one), then a Ralph loop is kicked off via ralph.cmd. If the loop finishes
successfully and more files remain in the goals folder, the process
repeats until the goals folder is empty.
"""

import argparse
import os
import shutil
import signal
import subprocess
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "ralphman"))
import settings as loop_settings  # noqa: E402  (path set up above)

# The feeder is launched by RalphMan as a detached process. When RalphMan
# shuts down it kills this process tree, but if the feeder is ever run on
# its own we still want Ctrl-C to take the running loop down with it.
if os.name != "nt":
    try:
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    except (OSError, ValueError):
        pass

# Ensure this process (and any Python child it spawns) is unbuffered so log
# output reaches feeder.log as it is written.
os.environ.setdefault("PYTHONUNBUFFERED", "1")

ROOT = os.path.dirname(os.path.abspath(__file__))
GOALS_DIR = os.path.join(ROOT, "goals")
GOAL_FILE = os.path.join(ROOT, "GOAL.md")
PROGRESS_FILE = os.path.join(ROOT, "PROGRESS.md")
RALPH_CMD = os.path.join(ROOT, "ralph.cmd")
POLL_INTERVAL = 2.0  # seconds between checks when the goals folder is empty

# Instance name: None means the default (unsuffixed) file names.
INSTANCE = None

# Settings store: constructed by configure() for the current instance.
# Tests may replace ralph_feeder.SETTINGS_STORE directly; load_loop_settings()
# honours that.
SETTINGS_STORE = None


def instance_suffix(instance=None):
    """Return the file-name suffix for an instance, or '' for the default.

    ``instance=None`` keeps the default instance (no suffix); an explicit
    name is sanitised so it is safe to use inside a file name.
    """
    if instance is None:
        return ""
    name = str(instance).strip()
    if not name:
        return ""
    safe = "".join(c if c.isalnum() or c in "-_" else "-" for c in name)
    safe = safe.strip("-") or "instance"
    return "-" + safe


def configure(workspace=None, goals=None, instance=None):
    """Point the feeder at a workspace (and optional goals dir / instance).

    Recomputes the module-level path constants so a single feeder process
    can be run against any workspace. With no arguments the defaults are
    restored (script directory, unsuffixed file names).
    """
    global ROOT, GOALS_DIR, GOAL_FILE, PROGRESS_FILE, RALPH_CMD
    global INSTANCE, LOOP_PID_FILE, SETTINGS_STORE
    ROOT = os.path.abspath(workspace) if workspace else \
        os.path.dirname(os.path.abspath(__file__))
    data_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "ralphman", "data")
    os.makedirs(data_dir, exist_ok=True)
    GOALS_DIR = os.path.abspath(goals) if goals else os.path.join(ROOT, "goals")
    GOAL_FILE = os.path.join(ROOT, "GOAL.md")
    PROGRESS_FILE = os.path.join(ROOT, "PROGRESS.md")
    RALPH_CMD = os.path.join(ROOT, "ralph.cmd")
    INSTANCE = instance
    suffix = instance_suffix(instance)
    LOOP_PID_FILE = os.path.join(data_dir, "loop%s.pid" % suffix)
    # The settings store owns the settings file path (instance suffixing is
    # derived inside the store via settings_path()).
    SETTINGS_STORE = loop_settings.SettingsStore(
        path=os.path.join(data_dir, "settings%s.json" % suffix))


def parse_args(argv=None):
    """Parse the feeder CLI. Returns the parsed arguments."""
    parser = argparse.ArgumentParser(
        description="Ralph Feeder: promotes goal files and runs Ralph loops.")
    parser.add_argument("--workspace", default=None,
                        help="Workspace root the loop runs in "
                             "(default: the directory containing this script).")
    parser.add_argument("--goals", default=None,
                        help="Goals folder to monitor "
                             "(default: <workspace>/goals).")
    parser.add_argument("--instance", default=None,
                        help="Instance name; suffixes the pid and settings "
                             "files so multiple feeders can run side by side.")
    return parser.parse_args(argv)


def log(message):
    print("[ralph_feeder] %s" % message, flush=True)


def next_goal_file():
    """Return the alphabetically first file in the goals folder, or None."""
    if not os.path.isdir(GOALS_DIR):
        return None
    entries = sorted(
        name for name in os.listdir(GOALS_DIR)
        if os.path.isfile(os.path.join(GOALS_DIR, name))
    )
    if not entries:
        return None
    return os.path.join(GOALS_DIR, entries[0])


def clear_progress_file():
    """Empty the progress file so a new loop starts with a clean slate."""
    try:
        with open(PROGRESS_FILE, "w", encoding="utf-8") as fh:
            fh.write("")
        log("Cleared PROGRESS.md for the new loop.")
    except OSError as exc:
        log("WARNING: could not clear PROGRESS.md: %s" % exc)


def promote_goal_file():
    """Move the next goal file into the root folder as GOAL.md.

    Before the new loop starts, the contents of PROGRESS.md are cleared so
    the loop does not inherit progress notes from the previous goal.
    """
    source = next_goal_file()
    if source is None:
        return False
    shutil.move(source, GOAL_FILE)
    log("Moved %s -> GOAL.md" % os.path.basename(source))
    clear_progress_file()
    return True


configure()


def _write_loop_pid(pid):
    """Record the loop pid so RalphMan can stop it even after the feeder exits."""
    try:
        os.makedirs(os.path.dirname(LOOP_PID_FILE), exist_ok=True)
        with open(LOOP_PID_FILE, "w", encoding="utf-8") as fh:
            fh.write(str(pid))
    except OSError:
        pass


def _clear_loop_pid():
    try:
        os.remove(LOOP_PID_FILE)
    except OSError:
        pass


def load_loop_settings():
    """Read the loop settings file. Returns (settings, error).

    The settings are re-read before every loop, so changes made while a
    loop is running apply to the next loop.
    """
    try:
        return SETTINGS_STORE.load(), None
    except ValueError as exc:
        return None, str(exc)


def run_ralph_loop():
    """Kick off a Ralph loop via ralph.cmd. Returns True on success."""
    if not os.path.isfile(RALPH_CMD):
        log("ERROR: %s not found; cannot start Ralph loop." % RALPH_CMD)
        return False
    settings, error = load_loop_settings()
    if settings is None:
        log("ERROR: invalid loop settings: %s" % error)
        return False
    extra_args = loop_settings.build_ralph_args(settings)
    log("Starting Ralph loop with settings: %s" % " ".join(extra_args))
    try:
        if os.name == "nt":
            command = ["cmd", "/c", RALPH_CMD] + extra_args
        else:
            command = ["bash", os.path.join(ROOT, "ralph.sh")] + extra_args
        command += ["--workspace", ROOT]
        process = subprocess.Popen(command, cwd=ROOT)
    except OSError as exc:
        log("ERROR: failed to run ralph.cmd: %s" % exc)
        return False
    _write_loop_pid(process.pid)
    try:
        result = process.wait()
    finally:
        _clear_loop_pid()
    if result == 0:
        log("Ralph loop finished successfully.")
        return True
    log("Ralph loop exited with code %d." % result)
    return False


def process_queue():
    """Process all queued goal files until the goals folder is empty."""
    while promote_goal_file():
        if not run_ralph_loop():
            log("Stopping: Ralph loop did not finish successfully.")
            return False
    return True


def main(argv=None):
    args = parse_args(argv)
    configure(workspace=args.workspace, goals=args.goals, instance=args.instance)
    log("Monitoring goals folder: %s" % GOALS_DIR)
    if INSTANCE:
        log("Instance: %s (loop pid file: %s, settings: %s)"
            % (INSTANCE, LOOP_PID_FILE, SETTINGS_STORE.path))
    if not os.path.isdir(GOALS_DIR):
        os.makedirs(GOALS_DIR)
        log("Created goals folder.")
    while True:
        if next_goal_file() is None:
            time.sleep(POLL_INTERVAL)
            continue
        if not process_queue():
            sys.exit(1)
        log("Goals folder is empty; waiting for new files...")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        log("Interrupted by user; exiting cleanly.")
        sys.exit(0)
