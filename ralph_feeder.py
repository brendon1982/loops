#!/usr/bin/env python3
"""ralph_feeder - dependency free feeder for Ralph loops.

Monitors a goals folder. When files are present, the alphabetically first
file is moved into the root folder as GOAL.md (overwriting any existing
one), then a Ralph loop is kicked off via ralph.cmd. If the loop finishes
successfully and more files remain in the goals folder, the process
repeats until the goals folder is empty.
"""

import os
import shutil
import subprocess
import sys
import time

# Ensure this process (and any Python child it spawns) is unbuffered so log
# output reaches feeder.log as it is written.
os.environ.setdefault("PYTHONUNBUFFERED", "1")

ROOT = os.path.dirname(os.path.abspath(__file__))
GOALS_DIR = os.path.join(ROOT, "goals")
GOAL_FILE = os.path.join(ROOT, "GOAL.md")
RALPH_CMD = os.path.join(ROOT, "ralph.cmd")
POLL_INTERVAL = 2.0  # seconds between checks when the goals folder is empty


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


def promote_goal_file():
    """Move the next goal file into the root folder as GOAL.md."""
    source = next_goal_file()
    if source is None:
        return False
    shutil.move(source, GOAL_FILE)
    log("Moved %s -> GOAL.md" % os.path.basename(source))
    return True


def run_ralph_loop():
    """Kick off a Ralph loop via ralph.cmd. Returns True on success."""
    if not os.path.isfile(RALPH_CMD):
        log("ERROR: %s not found; cannot start Ralph loop." % RALPH_CMD)
        return False
    log("Starting Ralph loop...")
    try:
        result = subprocess.call(["cmd", "/c", RALPH_CMD], cwd=ROOT)
    except OSError as exc:
        log("ERROR: failed to run ralph.cmd: %s" % exc)
        return False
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


def main():
    log("Monitoring goals folder: %s" % GOALS_DIR)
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
