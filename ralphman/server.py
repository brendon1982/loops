#!/usr/bin/env python3
"""RalphMan - dependency free web UI for managing Ralph.

Serves a single page application (static/index.html) and a small JSON API
built on Python's built-in http.server. The API provides:

* CRUD access to the files in the goals folder.
* Start / stop control for the Ralph Feeder (ralph_feeder.py).
* A live tail of the Ralph Feeder's log output.

Run with:  python server.py [--port 8000]
"""

from __future__ import annotations

import argparse
import json
import os
import queue
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlparse

import settings as loop_settings
import chat_engine
import events as event_bus_module
import turns as turn_manager_module
from chats import ChatNotFoundError, ChatStore

try:
    from ralphman import board as board_module
    from ralphman import log_exporter as log_exporter_module
    from ralphman import scheduler as scheduler_module
except ImportError:  # running with ralphman/ itself on sys.path (server)
    import board as board_module
    import log_exporter as log_exporter_module
    import scheduler as scheduler_module

# --------------------------------------------------------------------------
# Index rendering (skeleton + partials)
# --------------------------------------------------------------------------

PARTIAL_MARKER_RE = re.compile(r"<!--\s*partial:\s*([^\s>]+?)\s*-->")


def _render_index():
    """Assemble the index page from static/index.html and its partials.

    Reads the skeleton template and replaces each `<!-- partial: NAME -->`
    marker with the contents of static/partials/NAME. Partial names are
    resolved against STATIC_DIR/partials/ only; names containing `..` or a
    path separator are rejected. Raises OSError/ValueError on failure so the
    caller can turn them into a 500.
    """
    partials_dir = os.path.join(STATIC_DIR, "partials")
    with open(os.path.join(STATIC_DIR, "index.html"), "r",
              encoding="utf-8") as fh:
        template = fh.read()

    def _substitute(match):
        name = match.group(1)
        if ".." in name or "/" in name or "\\" in name:
            raise ValueError("Invalid partial name: %s" % name)
        full = os.path.join(partials_dir, name)
        if not os.path.isfile(full):
            raise OSError("Missing partial: %s" % name)
        with open(full, "r", encoding="utf-8") as fh:
            return fh.read()

    return PARTIAL_MARKER_RE.sub(_substitute, template).encode("utf-8")


# --------------------------------------------------------------------------
# Paths
# --------------------------------------------------------------------------

APP_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(APP_DIR, "static")
ROOT_DIR = os.path.dirname(APP_DIR)          # workspace root (ralph lives here)
GOALS_DIR = os.path.join(ROOT_DIR, "goals")
RUNS_DIR = os.path.join(ROOT_DIR, ".ralph")
FEEDER_SCRIPT = os.path.join(ROOT_DIR, "ralph_feeder.py")
DATA_DIR = os.path.join(APP_DIR, "data")
FEEDER_LOG = os.path.join(DATA_DIR, "feeder.log")
FEEDER_PID_FILE = os.path.join(DATA_DIR, "feeder.pid")
LOOP_PID_FILE = os.path.join(DATA_DIR, "loop.pid")

# Instance name: None means the default (unsuffixed) file names.
INSTANCE = None

# Chat storage: the catalogue database and the ChatStore abstraction.
# The store is created lazily (see get_chat_store()) so that merely
# importing this module never touches the real data directory.
CHAT_DB_FILE = os.path.join(DATA_DIR, "chats.db")
chat_store = None

# Settings storage: the SettingsStore abstraction. Like the chat store it
# is created lazily (see get_settings_store()) so importing this module
# never touches the real data directory.
settings_store = None

# Board storage: the Kanban catalogue database and the BoardStore
# abstraction. Like the other stores it is (re)built by configure().
BOARD_DB_FILE = os.path.join(DATA_DIR, "board.db")
board_store = None

# The in-server scheduler thread (goal 03). Built lazily by
# get_scheduler(); configure() stops any running instance first.
scheduler = None

# The in-server log exporter thread (goal 06): mirrors goal-database
# events out to the .ralph tree. Started/stopped with the server.
log_exporter = None


def get_chat_store() -> ChatStore:
    """Return the module-level ChatStore, constructing it on first use.

    Lazy construction keeps ``import server`` free of side effects: no
    data directory and no catalogue database are created until a chat is
    actually accessed (or ``configure()`` is called). Tests may replace
    ``server.chat_store`` directly; this function honours that.
    """
    global chat_store
    if chat_store is None:
        chat_store = ChatStore(CHAT_DB_FILE)
    return chat_store


def get_board_store() -> board_module.BoardStore:
    """Return the module-level BoardStore, constructing it on first use.

    Mirrors :func:`get_chat_store`: lazy construction keeps ``import
    server`` free of side effects, and tests may replace
    ``server.board_store`` directly; this function honours that.
    """
    global board_store
    if board_store is None:
        board_store = board_module.BoardStore(BOARD_DB_FILE)
    return board_store


def get_settings_store() -> loop_settings.SettingsStore:
    """Return the module-level SettingsStore, constructing it on first use.

    Mirrors :func:`get_chat_store`: lazy construction keeps ``import
    server`` free of side effects, and tests may replace
    ``server.settings_store`` directly; this function honours that.
    """
    global settings_store
    if settings_store is None:
        settings_store = loop_settings.SettingsStore()
    return settings_store


def configure(root=None, instance=None, data_dir=None):
    """Point RalphMan at a workspace root (and optional instance name).

    Recomputes the module-level path constants. With no arguments the
    defaults are restored (server's parent directory, unsuffixed files),
    so running one server per instance needs no flags at all.

    ``data_dir`` optionally relocates the data directory (pid/log files,
    settings and chat databases). When ``None`` the module default
    ``APP_DIR/data`` is used, exactly as before. Tests pass a temp dir so
    they never write into the real data directory.
    """
    global DATA_DIR
    global ROOT_DIR, GOALS_DIR, RUNS_DIR, FEEDER_SCRIPT
    global FEEDER_LOG, FEEDER_PID_FILE, LOOP_PID_FILE, INSTANCE
    global CHAT_DB_FILE, chat_store
    global settings_store
    global BOARD_DB_FILE, board_store, scheduler, log_exporter
    DATA_DIR = os.path.abspath(data_dir) if data_dir else os.path.join(APP_DIR, "data")
    ROOT_DIR = os.path.abspath(root) if root else os.path.dirname(APP_DIR)
    GOALS_DIR = os.path.join(ROOT_DIR, "goals")
    RUNS_DIR = os.path.join(ROOT_DIR, ".ralph")
    FEEDER_SCRIPT = os.path.join(ROOT_DIR, "ralph_feeder.py")
    INSTANCE = instance
    suffix = loop_settings.instance_suffix(instance)
    os.makedirs(DATA_DIR, exist_ok=True)
    FEEDER_LOG = os.path.join(DATA_DIR, "feeder%s.log" % suffix)
    FEEDER_PID_FILE = os.path.join(DATA_DIR, "feeder%s.pid" % suffix)
    LOOP_PID_FILE = os.path.join(DATA_DIR, "loop%s.pid" % suffix)
    CHAT_DB_FILE = os.path.join(DATA_DIR, "chats%s.db" % suffix)
    # Close the previous store's cached per-chat connections before
    # replacing it, so reconfiguring does not leak SQLite handles.
    if chat_store is not None:
        chat_store.close()
    chat_store = ChatStore(CHAT_DB_FILE)
    # Rebuild the settings store so its path is re-resolved for the new
    # data directory / instance. Settings are stateless files, so there is
    # nothing to close - only the path changes.
    settings_store = loop_settings.SettingsStore(
        path=os.path.join(DATA_DIR, "settings%s.json" % suffix))
    # Stop any running scheduler before repointing the board store: the
    # scheduler is a thread in this process, so stopping it cancels any
    # running loop and waits for it - nothing is orphaned.
    if scheduler is not None:
        scheduler.stop()
    scheduler = None
    # Stop the exporter before repointing the board store: it reads the
    # store to enumerate goal databases, and its final flush should land
    # against the old target root.
    if log_exporter is not None:
        log_exporter.stop()
    log_exporter = None
    BOARD_DB_FILE = os.path.join(DATA_DIR, "board.db")
    board_store = board_module.BoardStore(BOARD_DB_FILE)

MAX_FILE_SIZE = 1024 * 1024                  # 1 MiB limit for file contents
LOG_TAIL_BYTES = 64 * 1024                   # how much of the log to return

# SSE stream settings: heartbeat interval and the queue pull timeout.
SSE_HEARTBEAT_SECONDS = 15.0
# Set by shutdown_all() so held-open SSE handlers exit promptly.
sse_shutdown = threading.Event()

# Re-exported so tests (and the handler) can catch a busy chat.
TurnBusyError = turn_manager_module.TurnBusyError

# --------------------------------------------------------------------------
# Feeder process management
# --------------------------------------------------------------------------

_feeder_lock = threading.Lock()
_feeder_process = None                       # subprocess.Popen or None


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
        if not os.path.isfile(FEEDER_SCRIPT):
            return False, "Feeder script not found: %s" % FEEDER_SCRIPT
        creationflags = 0
        if os.name == "nt":
            creationflags = subprocess.CREATE_NEW_PROCESS_GROUP
        log_file = open(FEEDER_LOG, "a", encoding="utf-8")
        env = dict(os.environ)
        env["PYTHONUNBUFFERED"] = "1"
        try:
            feeder_command = [sys.executable, "-u", FEEDER_SCRIPT,
                              "--workspace", ROOT_DIR]
            if INSTANCE:
                feeder_command += ["--instance", INSTANCE]
            proc = subprocess.Popen(
                feeder_command,
                cwd=ROOT_DIR,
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
        with open(FEEDER_PID_FILE, "r", encoding="utf-8") as fh:
            return int(fh.read().strip())
    except (OSError, ValueError):
        return None


def _write_pid(pid: int) -> None:
    with open(FEEDER_PID_FILE, "w", encoding="utf-8") as fh:
        fh.write(str(pid))


def _clear_pid() -> None:
    try:
        os.remove(FEEDER_PID_FILE)
    except OSError:
        pass


def _read_loop_pid():
    try:
        with open(LOOP_PID_FILE, "r", encoding="utf-8") as fh:
            return int(fh.read().strip())
    except (OSError, ValueError):
        return None


def _write_loop_pid(pid: int) -> None:
    with open(LOOP_PID_FILE, "w", encoding="utf-8") as fh:
        fh.write(str(pid))


def _clear_loop_pid() -> None:
    try:
        os.remove(LOOP_PID_FILE)
    except OSError:
        pass


# (LOOP_PID_FILE is defined in configure() above.)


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

    Also stops the in-server scheduler (cancelling any running loop and
    waiting for it, so no tool subprocess is orphaned), cancels every
    running chat turn, tells the SSE handlers to drain and exit, waits
    briefly for the turn workers, and closes the chat store so every
    cached per-chat SQLite connection is released cleanly instead of
    being finalized by garbage collection (which would emit
    ``ResourceWarning: unclosed database``).
    """
    if scheduler is not None:
        scheduler.stop()
    if log_exporter is not None:
        log_exporter.stop()
    _stop_card_poller()
    feeder_stop()
    stop_loop()
    turn_manager_module.manager.cancel_all()
    sse_shutdown.set()
    turn_manager_module.manager.wait_all(timeout=5.0)
    if chat_store is not None:
        chat_store.close()


# --------------------------------------------------------------------------
# Scheduler (in-server thread, goal 03)
# --------------------------------------------------------------------------

def _build_loop_settings() -> "ralph2.settings.Settings":
    """Build a ralph2 Settings from the current settings store.

    The API key follows the same convention as ``ralph/main.py``:
    ``RALPH_API_KEY`` or ``OPENAI_API_KEY`` from the environment.
    """
    from ralph2.settings import Settings

    data = get_settings()
    return Settings(
        base_url=data["baseUrl"],
        api_key=(os.environ.get("RALPH_API_KEY")
                 or os.environ.get("OPENAI_API_KEY", "")),
        model=data["model"],
        max_iterations=data["maxIterations"],
        max_steps=data["maxSteps"],
        progress_steps=data["progressSteps"],
        command_timeout=float(data["commandTimeout"]),
        max_output=int(data["maxOutput"]),
        max_tokens=int(data["maxTokens"]),
        poll_interval=float(data["pollInterval"]),
        kill_grace_timeout=float(data["killGraceTimeout"]),
        taskkill_timeout=float(data["taskkillTimeout"]),
        max_write_size=int(data["maxWriteSize"]),
        max_edit_hunks=int(data["maxEditHunks"]),
        interval=float(data["interval"]),
    )


def _run_card_loop(card: dict, cancel_event: threading.Event):
    """Production loop runner: run the ralph2 engine for one card.

    Called by the scheduler on its worker thread. The card's goal text
    comes from its goal database; events go to the goal database via
    :class:`ralph2.sinks.SqliteEventSink`. Returns a
    :class:`ralph2.engine.LoopResult`.
    """
    import sqlite3

    from ralph2.engine import run_loop
    from ralph2.sinks import SqliteEventSink

    goal_db = card.get("goal_db")
    if not goal_db or not os.path.isfile(goal_db):
        from ralph2.engine import LoopResult
        return LoopResult("failed", error="goal database not found: %s"
                          % (goal_db or "<none>"))
    conn = sqlite3.connect(goal_db)
    try:
        row = conn.execute(
            "SELECT title, body, prompt FROM goal WHERE id = 1").fetchone()
    finally:
        conn.close()
    goal_text = ""
    if row:
        goal_text = "\n\n".join(part for part in row if part)
    sink = SqliteEventSink(goal_db)
    shell, shell_kind, shell_label = _detect_chat_shell()
    return run_loop(
        goal_text=goal_text,
        workspace=ROOT_DIR,
        sink=sink,
        settings=_build_loop_settings(),
        cancel_event=cancel_event,
        shell=shell,
        shell_kind=shell_kind,
        shell_label=shell_label,
    )


def get_scheduler() -> scheduler_module.Scheduler:
    """Return the module-level Scheduler, constructing it on first use.

    The scheduler is a daemon thread inside this process (never a
    subprocess), wired with the real board store and the ralph2 loop
    runner. Tests may replace ``server.scheduler`` directly.
    """
    global scheduler
    if scheduler is None:
        scheduler = scheduler_module.Scheduler(get_board_store(),
                                               _run_card_loop)
    return scheduler


def get_log_exporter() -> log_exporter_module.LogExporter:
    """Return the module-level LogExporter, constructing it on first use.

    The exporter is a daemon thread inside this process, wired with the
    real board store and the workspace's ``.ralph`` directory. Tests may
    replace ``server.log_exporter`` directly.
    """
    global log_exporter
    if log_exporter is None:
        log_exporter = log_exporter_module.LogExporter(
            get_board_store(), target_root=RUNS_DIR)
    return log_exporter


def scheduler_status() -> dict:
    """Scheduler status for the goal 04 API: running? current card?"""
    sched = get_scheduler()
    return {
        "running": sched.is_running,
        "currentCardId": sched.current_card_id,
    }


def scheduler_start() -> tuple[bool, str]:
    """Start the scheduler thread. Returns (ok, message)."""
    sched = get_scheduler()
    if sched.is_running:
        return False, "Scheduler is already running."
    sched.recover()
    sched.start()
    _publish_board("scheduler_status",
                   {"running": True, "currentCardId": None})
    return True, "Scheduler started."


def scheduler_stop() -> tuple[bool, str]:
    """Stop the scheduler (cancelling any running loop). (ok, message)."""
    sched = scheduler
    if sched is None or not sched.is_running:
        return False, "Scheduler is not running."
    sched.stop()
    _publish_board("scheduler_status",
                   {"running": False, "currentCardId": None})
    return True, "Scheduler stopped."


def scheduler_stop_current() -> tuple[bool, str]:
    """Stop the currently running loop; the scheduler keeps running."""
    sched = scheduler
    if sched is None or not sched.is_running:
        return False, "Scheduler is not running."
    if not sched.stop_current():
        return False, "No loop is running."
    return True, "Loop stop requested."


# --------------------------------------------------------------------------
# Board API helpers (goal 04)
# --------------------------------------------------------------------------

#: Card ids are uuid4 hex (see board.create_card); anything else is a 404.
_CARD_ID_RE = re.compile(r"^[0-9a-f]{32}$")

#: SSE channel names: the board channel plus per-card channels.
BOARD_CHANNEL = "board"
CARD_CHANNEL_PREFIX = "card-"

#: How often the card-event poller checks watched goal databases.
CARD_POLL_INTERVAL = 0.5


def validate_card_id(card_id: str) -> str:
    """Validate a card id; raises ValueError (mapped to 404) if invalid."""
    card_id = (card_id or "").strip()
    if not _CARD_ID_RE.match(card_id):
        raise ValueError("Card not found: %s" % card_id)
    return card_id


def _publish_board(event_type: str, payload: dict) -> None:
    """Publish one event on the board-scoped SSE channel."""
    event_bus_module.bus.publish(BOARD_CHANNEL, event_type, payload)


def _card_channel(card_id: str) -> str:
    return CARD_CHANNEL_PREFIX + card_id


# -- card-event poller -------------------------------------------------------
#
# Design decision (documented per the goal): the ``card-<id>`` SSE channel
# is fed by **poll-and-publish from the server**, not by the engine.
# The ralph2 engine writes events straight into the goal database and
# stays free of any server dependency; a daemon thread in the server
# polls each watched goal DB for rows past a high-water mark and
# publishes them on the bus. The poller starts lazily on the first
# ``card-<id>`` subscription and stops when the last one unsubscribes.

_card_poll_lock = threading.Lock()
_card_poll_thread: threading.Thread | None = None
_card_poll_stop = threading.Event()
_card_watch: dict[str, float] = {}   # card_id -> last published seq


def _ensure_card_poller() -> None:
    """Start the card-event poller thread if it is not running."""
    global _card_poll_thread
    with _card_poll_lock:
        if _card_poll_thread is not None and _card_poll_thread.is_alive():
            return
        _card_poll_stop.clear()
        _card_poll_thread = threading.Thread(
            target=_card_poll_loop, name="ralphman-card-poller",
            daemon=True)
        _card_poll_thread.start()


def _stop_card_poller() -> None:
    """Signal the poller to stop (called when no card channels remain)."""
    _card_poll_stop.set()


def _card_poll_loop() -> None:
    """Poll watched goal DBs and publish new event rows on the bus."""
    while not _card_poll_stop.is_set():
        with _card_poll_lock:
            watched = list(_card_watch.items())
        for card_id, last_seq in watched:
            try:
                events = _read_goal_events(card_id, after_seq=last_seq,
                                           limit=None)
            except (OSError, sqlite3.Error):
                continue
            if not events:
                continue
            new_seq = events[-1]["seq"]
            with _card_poll_lock:
                current = _card_watch.get(card_id)
                if current is not None and current < new_seq:
                    _card_watch[card_id] = new_seq
            for event in events:
                event_bus_module.bus.publish(
                    _card_channel(card_id), "card_event", event)
        if _card_poll_stop.wait(CARD_POLL_INTERVAL):
            break


def _subscribe_card_channel(card_id: str) -> queue.Queue:
    """Subscribe to a card channel, starting the poller if needed."""
    q = event_bus_module.bus.subscribe(_card_channel(card_id))
    with _card_poll_lock:
        if card_id not in _card_watch:
            # Start from the current high-water mark: the client is
            # expected to fetch older events via the paged endpoint.
            try:
                events = _read_goal_events(card_id, after_seq=0, limit=None)
                _card_watch[card_id] = events[-1]["seq"] if events else 0
            except (OSError, sqlite3.Error):
                _card_watch[card_id] = 0
    _ensure_card_poller()
    return q


def _unsubscribe_card_channel(card_id: str, q: queue.Queue) -> None:
    """Unsubscribe from a card channel; stop the poller when idle."""
    event_bus_module.bus.unsubscribe(_card_channel(card_id), q)
    with _card_poll_lock:
        if not any(name.startswith(CARD_CHANNEL_PREFIX)
                   for name in event_bus_module.bus.channels()):
            _card_watch.clear()
            _stop_card_poller()


# -- board endpoints ---------------------------------------------------------

def board_snapshot() -> dict:
    """All cards grouped by column, each list ordered by position."""
    return get_board_store().list_cards_by_column()


def create_board_card(title: str, description: str = "",
                      goal_text: str = "") -> dict:
    """Create a backlog card, its goal DB, and its goal text row.

    The goal text is split into the goal table's title/body/prompt
    columns: the first line becomes ``title``, the rest ``body``.
    """
    title = (title or "").strip()
    if not title:
        raise ValueError("Card title must not be empty.")
    store = get_board_store()
    card = store.create_card(title, description=description or "")
    _write_goal_text(card["goal_db"], title, goal_text or "")
    _publish_board("card_created", {"card": card})
    return card


def get_board_card(card_id: str) -> dict:
    """Card metadata plus its goal text."""
    validate_card_id(card_id)
    store = get_board_store()
    card = store.get_card(card_id)  # raises CardNotFoundError -> 404
    card["goal"] = _read_goal_text(card["goal_db"])
    return card


def update_board_card(card_id: str, title: str = None,
                      description: str = None,
                      goal_text: str = None) -> dict:
    """Edit a card. Only backlog cards are editable (409 otherwise)."""
    validate_card_id(card_id)
    store = get_board_store()
    card = store.get_card(card_id)
    if card["column"] != "backlog":
        raise ValueError("Only backlog cards can be edited.")
    if title is not None or description is not None:
        card = store.update_card(card_id, title=title,
                                 description=description)
    if goal_text is not None:
        # The goal row's title follows the card's (possibly just edited)
        # title; the goal text supplies the body.
        _write_goal_text(card["goal_db"], card["title"], goal_text)
        card["goal"] = _read_goal_text(card["goal_db"])
    _publish_board("card_updated", {"card": card})
    return card


def delete_board_card(card_id: str) -> None:
    """Delete a card and its goal DB. Wip cards are refused (409)."""
    validate_card_id(card_id)
    store = get_board_store()
    card = store.get_card(card_id)
    if card["column"] == "wip":
        raise ValueError("Cannot delete a card while it is in wip.")
    store.delete_card(card_id)
    _publish_board("card_deleted", {"cardId": card_id})


def move_board_card(card_id: str, column: str = None,
                    position: float = None) -> dict:
    """Move a card to another column and/or position.

    Validation: unknown card -> 404 (CardNotFoundError); invalid column
    -> 400 (ValueError from the store); moving a wip card manually is
    refused -> 409 (only the scheduler moves cards in/out of wip).
    """
    validate_card_id(card_id)
    store = get_board_store()
    card = store.get_card(card_id)
    if card["column"] == "wip":
        raise ValueError("A wip card cannot be moved manually; "
                         "only the scheduler moves cards in/out of wip.")
    if column is None:
        column = card["column"]
    if position is None:
        card = store.move_card(card_id, column, reason="user")
    else:
        position = float(position)
        if column == card["column"]:
            # Pure reordering within the same column: no history row.
            card = store.reorder(card_id, position)
        else:
            card = store.move_card(card_id, column, position=position,
                                   reason="user")
    _publish_board("card_moved", {"card": card})
    return card


def stop_board_card(card_id: str) -> tuple[bool, str]:
    """Stop the running loop for a wip card (the scheduler keeps running)."""
    validate_card_id(card_id)
    store = get_board_store()
    card = store.get_card(card_id)
    if card["column"] != "wip":
        return False, "Only wip cards can be stopped."
    sched = scheduler
    if sched is None or not sched.is_running:
        return False, "Scheduler is not running."
    if sched.current_card_id != card_id:
        return False, "No loop is running for this card."
    if not sched.stop_current():
        return False, "No loop is running."
    _publish_board("card_stop_requested", {"cardId": card_id})
    return True, "Loop stop requested."


def card_events(card_id: str, after_seq: int = 0, limit: int = 200) -> dict:
    """Paged event stream from the card's goal DB, oldest first."""
    validate_card_id(card_id)
    store = get_board_store()
    card = store.get_card(card_id)
    events = _read_goal_events(card_id, after_seq=after_seq, limit=limit)
    last_seq = events[-1]["seq"] if events else after_seq
    return {"cardId": card_id, "afterSeq": after_seq,
            "lastSeq": last_seq, "events": events}


def card_history(card_id: str) -> list[dict]:
    """Full movement history for one card, oldest first."""
    validate_card_id(card_id)
    get_board_store()  # existence of the store; history survives deletion
    return get_board_store().card_history(card_id)


def board_history(limit: int = 50, offset: int = 0) -> list[dict]:
    """Board-wide movement history, newest first, for paging."""
    return get_board_store().board_history(limit=limit, offset=offset)


# -- goal text helpers (the goal table in each card's goal DB) ---------------

def _connect_goal_db(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


def _write_goal_text(goal_db: str, title: str, goal_text: str) -> None:
    """Write the goal row: first line -> title, the rest -> body."""
    goal_text = goal_text or ""
    lines = goal_text.split("\n", 1)
    body = lines[1] if len(lines) > 1 else ""
    conn = _connect_goal_db(goal_db)
    try:
        conn.execute(
            "INSERT OR REPLACE INTO goal (id, title, body, prompt) "
            "VALUES (1, ?, ?, '')",
            (title, body))
        conn.commit()
    finally:
        conn.close()


def _read_goal_text(goal_db: str) -> dict:
    """Return the goal row as {title, body, prompt} (empty when absent)."""
    if not goal_db or not os.path.isfile(goal_db):
        return {"title": "", "body": "", "prompt": ""}
    conn = _connect_goal_db(goal_db)
    try:
        row = conn.execute(
            "SELECT title, body, prompt FROM goal WHERE id = 1").fetchone()
    finally:
        conn.close()
    if row is None:
        return {"title": "", "body": "", "prompt": ""}
    return {"title": row["title"], "body": row["body"],
            "prompt": row["prompt"]}


def _read_goal_events(card_id: str, after_seq: int = 0,
                      limit: int = 200) -> list[dict]:
    """Read event rows past ``after_seq`` from the card's goal DB."""
    store = get_board_store()
    card = store.get_card(card_id)
    goal_db = card.get("goal_db")
    if not goal_db or not os.path.isfile(goal_db):
        return []
    conn = _connect_goal_db(goal_db)
    try:
        if limit is None:
            rows = conn.execute(
                "SELECT seq, iteration, kind, step, payload, created "
                "FROM events WHERE seq > ? ORDER BY seq",
                (after_seq,)).fetchall()
        else:
            rows = conn.execute(
                "SELECT seq, iteration, kind, step, payload, created "
                "FROM events WHERE seq > ? ORDER BY seq LIMIT ?",
                (after_seq, limit)).fetchall()
    finally:
        conn.close()
    events = []
    for row in rows:
        try:
            payload = json.loads(row["payload"]) if row["payload"] else {}
        except ValueError:
            payload = {"raw": row["payload"]}
        events.append({
            "seq": row["seq"],
            "iteration": row["iteration"],
            "kind": row["kind"],
            "step": row["step"],
            "payload": payload,
            "created": row["created"],
        })
    return events


# --------------------------------------------------------------------------
# Loop settings helpers
# --------------------------------------------------------------------------

def get_settings() -> dict:
    """Return the current loop settings (defaults merged in)."""
    return get_settings_store().load()


def save_settings(data) -> dict:
    """Validate and save loop settings.

    Changes apply to the next loop: the feeder re-reads the settings file
    before every loop it starts, so saving while a loop runs is allowed.
    """
    return get_settings_store().save(data)


# --------------------------------------------------------------------------
# Chat helpers
# --------------------------------------------------------------------------

def list_chats() -> list[dict]:
    """Return the chat catalogue, oldest first."""
    return get_chat_store().list_chats()


def create_chat(title: str = None) -> dict:
    return get_chat_store().create_chat(title)


def get_chat(chat_id: str) -> dict:
    """Return the chat record plus its messages (oldest first).

    Also carries ``turnRunning``: whether a turn is currently running for
    the chat. Clients use it to reconcile the turn UI after an SSE
    reconnect (the terminal event may have been missed while the
    connection was down).
    """
    store = get_chat_store()
    chat = store.get_chat(chat_id)
    chat["messages"] = store.list_messages(chat_id)
    chat["turnRunning"] = turn_manager_module.manager.is_running(chat_id)
    return chat


def delete_chat(chat_id: str) -> None:
    """Delete a chat. Chats with a running turn are rejected (409).

    The client is expected to stop the turn first (``POST /stop``) and then
    delete; rejecting here avoids deleting a chat mid-turn.
    """
    if turn_manager_module.manager.is_running(chat_id):
        raise TurnBusyError("A turn is still running for this chat.")
    get_chat_store().delete_chat(chat_id)


def send_chat_message(chat_id: str, text: str) -> dict:
    """Validate a message and start a chat turn on a worker thread.

    Returns the chat record. Raises :class:`ValueError` for an empty
    message, :class:`ChatNotFoundError` for an unknown chat and
    :class:`turn_manager_module.TurnBusyError` when a turn is already
    running for the chat.
    """
    text = (text or "").strip()
    if not text:
        raise ValueError("Message must not be empty.")
    # Validate the chat exists before spawning anything.
    store = get_chat_store()
    store.get_chat(chat_id)
    settings = get_settings()
    shell, shell_kind, _shell_label = _detect_chat_shell()

    def run(turn):
        try:
            chat_engine.run_chat_turn(
                store=store,
                chat_id=chat_id,
                user_text=text,
                settings=settings,
                workspace=ROOT_DIR,
                shell=shell,
                shell_kind=shell_kind,
                command_timeout=float(settings["commandTimeout"]),
                max_output=int(settings["maxOutput"]),
                max_tokens=int(settings["maxTokens"]),
                poll_interval=float(settings["pollInterval"]),
                kill_grace_timeout=float(settings["killGraceTimeout"]),
                taskkill_timeout=float(settings["taskkillTimeout"]),
                max_write_size=int(settings["maxWriteSize"]),
                max_edit_hunks=int(settings["maxEditHunks"]),
                duplicate_stop_at=int(settings.get("chatDuplicateStopAt", 8)),
                emit=lambda event_type, payload: event_bus_module.bus.publish(
                    chat_id, event_type, payload),
                should_cancel=turn.cancel.is_set,
            )
            turn.state = "completed"
        except chat_engine.TurnCancelled:
            # The engine already published turn_cancelled on its exit path.
            turn.state = "cancelled"
        except Exception as exc:  # noqa: BLE001 - reported via turn state
            turn.error = str(exc) or exc.__class__.__name__
            turn.state = "error"
            event_bus_module.bus.publish(chat_id, "turn_error",
                                         {"chatId": chat_id,
                                          "error": turn.error})

    def on_error(turn, message):
        # Safety net for exceptions that escape run()'s own handling
        # (e.g. BaseException outside the engine's emit path): publish a
        # terminal event so the client's thinking indicator always clears.
        event_bus_module.bus.publish(chat_id, "turn_error",
                                     {"chatId": chat_id, "error": message})

    turn_manager_module.manager.start_turn(chat_id, run, on_error=on_error)
    return store.get_chat(chat_id)


def stop_chat_turn(chat_id: str) -> bool:
    """Request cancellation of the running turn. True if one was running."""
    return turn_manager_module.manager.stop_turn(chat_id)


def _detect_chat_shell():
    """Detect the shell the same way the Ralph loop does."""
    from tools.run_command import detect_shell
    return detect_shell()


def read_log(offset: int = 0, max_bytes: int = LOG_TAIL_BYTES) -> dict:
    """Return log text starting at byte offset, plus the new offset."""
    try:
        size = os.path.getsize(FEEDER_LOG)
    except OSError:
        return {"offset": 0, "eof": 0, "text": ""}
    if offset > size or offset < 0:
        offset = max(0, size - max_bytes)
    start = max(offset, size - max_bytes)
    with open(FEEDER_LOG, "rb") as fh:
        fh.seek(start)
        data = fh.read(max_bytes)
    return {"offset": start + len(data), "eof": size, "text": data.decode("utf-8", "replace")}


def clear_log() -> None:
    """Truncate the feeder log file so the UI Clear button really clears it."""
    try:
        with open(FEEDER_LOG, "r+b") as fh:
            fh.truncate(0)
    except FileNotFoundError:
        pass


# --------------------------------------------------------------------------
# Goals folder helpers
# --------------------------------------------------------------------------

_SAFE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._\-()]*$")


def ensure_goals_dir() -> None:
    os.makedirs(GOALS_DIR, exist_ok=True)


def list_goals() -> list[dict]:
    ensure_goals_dir()
    entries = []
    for name in sorted(os.listdir(GOALS_DIR)):
        path = os.path.join(GOALS_DIR, name)
        if not os.path.isfile(path):
            continue
        stat = os.stat(path)
        entries.append({
            "name": name,
            "size": stat.st_size,
            "modified": int(stat.st_mtime),
        })
    return entries


def validate_name(name: str) -> str:
    """Validate a goal file name. Returns the name or raises ValueError."""
    name = (name or "").strip()
    if not name or name in (".", "..") or "/" in name or "\\" in name:
        raise ValueError("Invalid file name.")
    if not _SAFE_NAME_RE.match(name):
        raise ValueError(
            "File name may contain letters, digits, spaces, '.', '_', '-', '(', ')' "
            "and must start with a letter or digit."
        )
    return name


def goal_path(name: str) -> str:
    return os.path.join(GOALS_DIR, name)


def read_goal(name: str) -> dict:
    path = goal_path(name)
    if not os.path.isfile(path):
        raise FileNotFoundError("Goal file not found: %s" % name)
    size = os.path.getsize(path)
    if size > MAX_FILE_SIZE:
        raise ValueError("File too large to display (%d bytes)." % size)
    with open(path, "r", encoding="utf-8") as fh:
        content = fh.read()
    return {"name": name, "size": size, "content": content}


def write_goal(name: str, content: str) -> dict:
    ensure_goals_dir()
    path = goal_path(name)
    data = content.encode("utf-8")
    if len(data) > MAX_FILE_SIZE:
        raise ValueError("File too large to save (%d bytes)." % len(data))
    with open(path, "wb") as fh:
        fh.write(data)
    return {"name": name, "size": len(data)}


def delete_goal(name: str) -> None:
    path = goal_path(name)
    if not os.path.isfile(path):
        raise FileNotFoundError("Goal file not found: %s" % name)
    os.remove(path)


def rename_goal(old: str, new: str) -> dict:
    src = goal_path(old)
    dst = goal_path(new)
    if not os.path.isfile(src):
        raise FileNotFoundError("Goal file not found: %s" % old)
    if os.path.exists(dst):
        raise ValueError("A file named '%s' already exists." % new)
    shutil.move(src, dst)
    return {"name": new}


# --------------------------------------------------------------------------
# Loop history (.ralph) helpers
# --------------------------------------------------------------------------

_RUN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._\-]*$")
_ITER_RE = re.compile(r"^iter-(\d+)\.(jsonl|system\.txt)$")


def validate_run_id(run_id: str) -> str:
    run_id = (run_id or "").strip()
    if not _RUN_ID_RE.match(run_id) or run_id in (".", ".."):
        raise ValueError("Invalid run id.")
    return run_id


def validate_iteration(iteration: int) -> int:
    if not isinstance(iteration, int) or iteration < 1:
        raise ValueError("Invalid iteration number.")
    return iteration


def list_runs() -> list[dict]:
    """List run folders in .ralph, newest first."""
    if not os.path.isdir(RUNS_DIR):
        return []
    runs = []
    for name in os.listdir(RUNS_DIR):
        path = os.path.join(RUNS_DIR, name)
        if not os.path.isdir(path):
            continue
        iterations = []
        for entry in os.listdir(path):
            m = _ITER_RE.match(entry)
            if m and entry.endswith(".jsonl"):
                iterations.append(int(m.group(1)))
        runs.append({
            "id": name,
            "iterations": sorted(set(iterations)),
            "modified": int(os.path.getmtime(path)),
        })
    runs.sort(key=lambda r: r["id"], reverse=True)
    return runs


def read_run(run_id: str) -> dict:
    """Return run config plus the list of iteration numbers."""
    run_dir = os.path.join(RUNS_DIR, run_id)
    if not os.path.isdir(run_dir):
        raise FileNotFoundError("Run not found: %s" % run_id)
    config = {}
    config_path = os.path.join(run_dir, "config.json")
    if os.path.isfile(config_path):
        try:
            with open(config_path, "r", encoding="utf-8") as fh:
                config = json.load(fh)
        except (OSError, ValueError):
            config = {"error": "Could not parse config.json"}
    iterations = []
    for entry in os.listdir(run_dir):
        m = _ITER_RE.match(entry)
        if m and entry.endswith(".jsonl"):
            iterations.append(int(m.group(1)))
    return {"id": run_id, "config": config, "iterations": sorted(set(iterations))}


def read_run_iteration(run_id: str, iteration: int) -> dict:
    """Return the parsed JSONL events and system prompt for one iteration."""
    run_dir = os.path.join(RUNS_DIR, run_id)
    if not os.path.isdir(run_dir):
        raise FileNotFoundError("Run not found: %s" % run_id)
    jsonl_path = os.path.join(run_dir, "iter-%02d.jsonl" % iteration)
    if not os.path.isfile(jsonl_path):
        raise FileNotFoundError(
            "Iteration %d not found in run %s." % (iteration, run_id))
    events = []
    with open(jsonl_path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                events.append(json.loads(line))
            except ValueError:
                events.append({"event": "parse_error", "line": line})
    system_prompt = ""
    system_path = os.path.join(run_dir, "iter-%02d.system.txt" % iteration)
    if os.path.isfile(system_path):
        try:
            with open(system_path, "r", encoding="utf-8") as fh:
                system_prompt = fh.read()
        except OSError:
            system_prompt = ""
    return {"id": run_id, "iteration": iteration, "events": events,
            "system_prompt": system_prompt}


# --------------------------------------------------------------------------
# HTTP handler
# --------------------------------------------------------------------------

class RalphManHandler(BaseHTTPRequestHandler):
    server_version = "RalphMan/1.0"

    # -- helpers -----------------------------------------------------------

    def log_message(self, fmt, *args):  # keep console quiet
        pass

    def _send_json(self, obj, status=200):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_error_json(self, message, status=400):
        self._send_json({"error": message}, status)

    def _read_body(self) -> bytes:
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_FILE_SIZE * 2:
            raise ValueError("Request body too large.")
        return self.rfile.read(length)

    # -- static files ------------------------------------------------------

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/api/goals":
            return self._send_json({"goals": list_goals()})
        if path.startswith("/api/goals/"):
            name = unquote(path[len("/api/goals/"):])
            try:
                return self._send_json(read_goal(name))
            except FileNotFoundError as exc:
                return self._send_error_json(str(exc), 404)
            except ValueError as exc:
                return self._send_error_json(str(exc), 400)
        if path == "/api/feeder/status":
            return self._send_json({"running": feeder_running(),
                                    "loopRunning": loop_running()})
        if path == "/api/feeder/log":
            offset = 0
            if "offset=" in parsed.query:
                try:
                    offset = int(parsed.query.split("offset=", 1)[1].split("&", 1)[0])
                except ValueError:
                    pass
            return self._send_json(read_log(offset))
        if path == "/api/settings":
            try:
                return self._send_json({"settings": get_settings()})
            except ValueError as exc:
                return self._send_error_json(str(exc), 500)
        if path == "/api/events":
            return self._serve_sse()
        if path == "/api/board":
            return self._send_json({"columns": board_snapshot()})
        if path == "/api/board/history":
            parsed = urlparse(self.path)
            params = {}
            for pair in parsed.query.split("&"):
                if "=" in pair:
                    key, value = pair.split("=", 1)
                    params[key] = value
            try:
                limit = int(params.get("limit", "50"))
                offset = int(params.get("offset", "0"))
            except ValueError:
                return self._send_error_json(
                    "limit and offset must be integers.", 400)
            try:
                return self._send_json({"history": board_history(
                    limit=limit, offset=offset)})
            except ValueError as exc:
                return self._send_error_json(str(exc), 400)
        if path.startswith("/api/board/cards/"):
            parts = [p for p in unquote(
                path[len("/api/board/cards/"):]).split("/") if p]
            try:
                card_id = validate_card_id(parts[0])
                if len(parts) == 1:
                    return self._send_json(get_board_card(card_id))
                if len(parts) == 2 and parts[1] == "events":
                    after_seq = 0
                    limit = 200
                    parsed = urlparse(self.path)
                    for pair in parsed.query.split("&"):
                        if "=" in pair:
                            key, value = pair.split("=", 1)
                            if key == "after_seq":
                                after_seq = int(value)
                            elif key == "limit":
                                limit = int(value)
                    if after_seq < 0 or limit < 0:
                        raise ValueError("after_seq and limit must be >= 0.")
                    return self._send_json(
                        card_events(card_id, after_seq=after_seq,
                                    limit=limit))
                if len(parts) == 2 and parts[1] == "history":
                    return self._send_json(
                        {"history": card_history(card_id)})
                raise ValueError("Not found.")
            except board_module.CardNotFoundError as exc:
                return self._send_error_json(str(exc), 404)
            except ValueError as exc:
                message = str(exc)
                if message == "Not found.":
                    return self._send_error_json(message, 404)
                if message.startswith("Card not found"):
                    return self._send_error_json(message, 404)
                return self._send_error_json(message, 400)
        if path == "/api/scheduler/status":
            return self._send_json(scheduler_status())
        if path == "/api/chats":
            return self._send_json({"chats": list_chats()})
        if path.startswith("/api/chats/"):
            chat_id = unquote(path[len("/api/chats/"):])
            try:
                return self._send_json(get_chat(chat_id))
            except ChatNotFoundError as exc:
                return self._send_error_json(str(exc), 404)
            except ValueError as exc:
                return self._send_error_json(str(exc), 400)
        if path == "/api/runs":
            return self._send_json({"runs": list_runs()})
        if path.startswith("/api/runs/"):
            parts = [p for p in unquote(path[len("/api/runs/"):]).split("/") if p]
            try:
                run_id = validate_run_id(parts[0])
                if len(parts) == 1:
                    return self._send_json(read_run(run_id))
                if len(parts) == 3 and parts[1] == "iterations":
                    iteration = validate_iteration(int(parts[2]))
                    return self._send_json(read_run_iteration(run_id, iteration))
                raise ValueError("Not found.")
            except FileNotFoundError as exc:
                return self._send_error_json(str(exc), 404)
            except (ValueError, IndexError):
                return self._send_error_json("Not found.", 404)
        if path == "/" or path == "/index.html":
            return self._serve_index()
        return self._serve_static(path.lstrip("/"), None)

    def _serve_index(self):
        """Serve the assembled index page (skeleton + partials)."""
        try:
            data = _render_index()
        except (OSError, ValueError) as exc:
            return self._send_error_json("Index render failed: %s" % exc, 500)
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        # The page must not be served from a stale browser cache.
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    def _serve_static(self, rel_path, content_type):
        safe = os.path.normpath(rel_path).replace("\\", "/")
        if safe.startswith("..") or safe.startswith("/"):
            return self._send_error_json("Not found", 404)
        full = os.path.join(STATIC_DIR, safe)
        if not os.path.isfile(full):
            return self._send_error_json("Not found", 404)
        if content_type is None:
            content_type = _guess_type(full)
        try:
            with open(full, "rb") as fh:
                data = fh.read()
        except OSError:
            return self._send_error_json("Not found", 404)
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        # Static assets (CSS/JS/HTML) must not be served from a stale
        # browser cache after fixes ship.
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    # -- Server-Sent Events --------------------------------------------------

    def _serve_sse(self):
        """Stream events over Server-Sent Events.

        ``GET /api/events?chatId=<id>`` subscribes to a single chat.
        ``GET /api/events?channel=<name>`` subscribes to a board-scoped
        channel: ``board`` (card create/move/delete and scheduler status
        changes) or ``card-<id>`` (new event rows for that card's goal
        DB, published by the server-side poll-and-publish thread - see
        :func:`_ensure_card_poller`). Either way the handler writes
        ``event:``/``data:`` frames until the client disconnects (write
        failure), the shutdown flag is set, or the subscriber's queue is
        dropped (client too slow). A ``: ping`` comment is sent every
        :data:`SSE_HEARTBEAT_SECONDS` so idle connections stay alive and
        dead ones are noticed.
        """
        parsed = urlparse(self.path)
        params = {}
        for pair in parsed.query.split("&"):
            if "=" in pair:
                key, value = pair.split("=", 1)
                params[key] = unquote(value)
        chat_id = params.get("chatId", "")
        channel = params.get("channel", "")
        if not chat_id and not channel:
            return self._send_error_json(
                "chatId or channel is required.", 400)
        if chat_id and channel:
            return self._send_error_json(
                "Provide either chatId or channel, not both.", 400)
        if channel:
            if not self._validate_sse_channel(channel):
                return
        else:
            try:
                get_chat_store().get_chat(chat_id)
            except ChatNotFoundError as exc:
                return self._send_error_json(str(exc), 404)
            except ValueError as exc:
                return self._send_error_json(str(exc), 400)

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True

        bus = event_bus_module.bus
        if channel:
            if channel.startswith(CARD_CHANNEL_PREFIX):
                q = _subscribe_card_channel(channel[len(CARD_CHANNEL_PREFIX):])
            else:
                q = bus.subscribe(channel)
        else:
            q = bus.subscribe(chat_id)
        try:
            while not sse_shutdown.is_set():
                try:
                    event = q.get(timeout=SSE_HEARTBEAT_SECONDS)
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
                    continue
                frame = "event: %s\ndata: %s\n\n" % (
                    event["type"], json.dumps(event["payload"]))
                self.wfile.write(frame.encode("utf-8"))
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass  # client is gone; just unsubscribe and exit
        finally:
            if channel:
                if channel.startswith(CARD_CHANNEL_PREFIX):
                    _unsubscribe_card_channel(
                        channel[len(CARD_CHANNEL_PREFIX):], q)
                else:
                    bus.unsubscribe(channel, q)
            else:
                bus.unsubscribe(chat_id, q)

    def _validate_sse_channel(self, channel: str) -> bool:
        """Validate a board-scoped SSE channel name; 400/404 on failure.

        Returns True when the channel is valid. ``board`` is always
        valid; ``card-<id>`` requires the card to exist (404 otherwise).
        """
        if channel == BOARD_CHANNEL:
            return True
        if channel.startswith(CARD_CHANNEL_PREFIX):
            card_id = channel[len(CARD_CHANNEL_PREFIX):]
            try:
                validate_card_id(card_id)
                get_board_store().get_card(card_id)
                return True
            except ValueError:
                self._send_error_json("Card not found: %s" % card_id, 404)
            except board_module.CardNotFoundError:
                self._send_error_json("Card not found: %s" % card_id, 404)
            return False
        self._send_error_json(
            "Invalid channel: %r (allowed: board, card-<id>)" % channel, 400)
        return False

    # -- goals CRUD --------------------------------------------------------


    def do_POST(self):
        parsed = urlparse(self.path)
        if parsed.path == "/api/goals":
            try:
                body = json.loads(self._read_body() or b"{}")
                name = validate_name(body.get("name", ""))
                content = body.get("content", "")
                if not isinstance(content, str):
                    raise ValueError("Content must be a string.")
                return self._send_json(write_goal(name, content), 201)
            except ValueError as exc:
                return self._send_error_json(str(exc), 400)
        if parsed.path == "/api/feeder/start":
            ok, message = feeder_start()
            return self._send_json({"ok": ok, "message": message}, 200 if ok else 409)
        if parsed.path == "/api/settings":
            try:
                body = json.loads(self._read_body() or b"{}")
                saved = save_settings(body)
                return self._send_json({"ok": True, "settings": saved})
            except ValueError as exc:
                return self._send_error_json(str(exc), 400)
        if parsed.path == "/api/board/cards":
            try:
                body = json.loads(self._read_body() or b"{}")
                title = body.get("title", "")
                description = body.get("description", "")
                goal_text = body.get("goal", "")
                for name, value in (("title", title),
                                    ("description", description),
                                    ("goal", goal_text)):
                    if not isinstance(value, str):
                        raise ValueError("%s must be a string." % name)
                return self._send_json(
                    create_board_card(title, description=description,
                                      goal_text=goal_text), 201)
            except ValueError as exc:
                return self._send_error_json(str(exc), 400)
        if parsed.path.startswith("/api/board/cards/") \
                and parsed.path.endswith("/move"):
            card_id = unquote(parsed.path[len("/api/board/cards/"):-len("/move")])
            try:
                body = json.loads(self._read_body() or b"{}")
                column = body.get("column")
                position = body.get("position")
                if column is not None and not isinstance(column, str):
                    raise ValueError("column must be a string.")
                if position is not None:
                    position = float(position)
                card = move_board_card(card_id, column=column,
                                       position=position)
                return self._send_json(card)
            except board_module.CardNotFoundError as exc:
                return self._send_error_json(str(exc), 404)
            except ValueError as exc:
                message = str(exc)
                if message.startswith("Card not found"):
                    return self._send_error_json(message, 404)
                if message.startswith("A wip card"):
                    return self._send_error_json(message, 409)
                return self._send_error_json(message, 400)
        if parsed.path.startswith("/api/board/cards/") \
                and parsed.path.endswith("/stop"):
            card_id = unquote(parsed.path[len("/api/board/cards/"):-len("/stop")])
            try:
                ok, message = stop_board_card(card_id)
            except board_module.CardNotFoundError as exc:
                return self._send_error_json(str(exc), 404)
            except ValueError as exc:
                message = str(exc)
                if message.startswith("Card not found"):
                    return self._send_error_json(message, 404)
                return self._send_error_json(message, 409)
            return self._send_json({"ok": ok, "message": message},
                                   200 if ok else 409)
        if parsed.path == "/api/scheduler/start":
            ok, message = scheduler_start()
            return self._send_json({"ok": ok, "message": message},
                                   200 if ok else 409)
        if parsed.path == "/api/chats":
            try:
                body = json.loads(self._read_body() or b"{}")
                title = body.get("title", "")
                if not isinstance(title, str):
                    raise ValueError("Title must be a string.")
                return self._send_json(create_chat(title), 201)
            except ValueError as exc:
                return self._send_error_json(str(exc), 400)
        if parsed.path.startswith("/api/chats/") and parsed.path.endswith("/messages"):
            chat_id = unquote(parsed.path[len("/api/chats/"):-len("/messages")])
            try:
                body = json.loads(self._read_body() or b"{}")
                text = body.get("text", "")
                if not isinstance(text, str):
                    raise ValueError("Message must be a string.")
                chat = send_chat_message(chat_id, text)
                return self._send_json(chat, 202)
            except ChatNotFoundError as exc:
                return self._send_error_json(str(exc), 404)
            except TurnBusyError as exc:
                return self._send_error_json(str(exc), 409)
            except ValueError as exc:
                return self._send_error_json(str(exc), 400)
        if parsed.path.startswith("/api/chats/") and parsed.path.endswith("/stop"):
            chat_id = unquote(parsed.path[len("/api/chats/"):-len("/stop")])
            try:
                get_chat_store().get_chat(chat_id)
            except ChatNotFoundError as exc:
                return self._send_error_json(str(exc), 404)
            except ValueError as exc:
                return self._send_error_json(str(exc), 400)
            if stop_chat_turn(chat_id):
                return self._send_json({"ok": True, "stopping": True})
            return self._send_error_json("No turn is running for this chat.", 409)
        return self._send_error_json("Not found", 404)

    def do_PUT(self):
        parsed = urlparse(self.path)
        if parsed.path.startswith("/api/board/cards/"):
            card_id = unquote(parsed.path[len("/api/board/cards/"):])
            try:
                body = json.loads(self._read_body() or b"{}")
                title = body.get("title")
                description = body.get("description")
                goal_text = body.get("goal")
                for name, value in (("title", title),
                                    ("description", description),
                                    ("goal", goal_text)):
                    if value is not None and not isinstance(value, str):
                        raise ValueError("%s must be a string." % name)
                card = update_board_card(card_id, title=title,
                                         description=description,
                                         goal_text=goal_text)
                return self._send_json(card)
            except board_module.CardNotFoundError as exc:
                return self._send_error_json(str(exc), 404)
            except ValueError as exc:
                message = str(exc)
                if message.startswith("Card not found"):
                    return self._send_error_json(message, 404)
                if "backlog" in message:
                    return self._send_error_json(message, 409)
                return self._send_error_json(message, 400)
        if parsed.path.startswith("/api/goals/"):
            old = unquote(parsed.path[len("/api/goals/"):])
            try:
                body = json.loads(self._read_body() or b"{}")
                new = validate_name(body.get("name", old))
                if new != old:
                    return self._send_json(rename_goal(old, new))
                content = body.get("content")
                if content is None:
                    raise ValueError("Content is required when saving.")
                if not isinstance(content, str):
                    raise ValueError("Content must be a string.")
                return self._send_json(write_goal(old, content))
            except FileNotFoundError as exc:
                return self._send_error_json(str(exc), 404)
            except ValueError as exc:
                return self._send_error_json(str(exc), 400)
        return self._send_error_json("Not found", 404)

    def do_DELETE(self):
        parsed = urlparse(self.path)
        if parsed.path.startswith("/api/goals/"):
            name = unquote(parsed.path[len("/api/goals/"):])
            try:
                delete_goal(name)
                return self._send_json({"ok": True})
            except FileNotFoundError as exc:
                return self._send_error_json(str(exc), 404)
            except OSError as exc:
                return self._send_error_json(str(exc), 500)
        if parsed.path == "/api/scheduler/stop":
            ok, message = scheduler_stop()
            return self._send_json({"ok": ok, "message": message},
                                   200 if ok else 409)
        if parsed.path.startswith("/api/board/cards/"):
            card_id = unquote(parsed.path[len("/api/board/cards/"):])
            try:
                delete_board_card(card_id)
                return self._send_json({"ok": True})
            except board_module.CardNotFoundError as exc:
                return self._send_error_json(str(exc), 404)
            except ValueError as exc:
                message = str(exc)
                if message.startswith("Card not found"):
                    return self._send_error_json(message, 404)
                if "wip" in message:
                    return self._send_error_json(message, 409)
                return self._send_error_json(message, 400)
            except OSError as exc:
                return self._send_error_json(str(exc), 500)
        if parsed.path == "/api/feeder/stop":
            ok, message = stop_feeder_and_loop()
            return self._send_json({"ok": ok, "message": message}, 200 if ok else 409)
        if parsed.path == "/api/feeder/log":
            clear_log()
            return self._send_json({"ok": True})
        if parsed.path.startswith("/api/chats/"):
            chat_id = unquote(parsed.path[len("/api/chats/"):])
            try:
                delete_chat(chat_id)
                return self._send_json({"ok": True})
            except ChatNotFoundError as exc:
                return self._send_error_json(str(exc), 404)
            except TurnBusyError as exc:
                return self._send_error_json(str(exc), 409)
            except OSError as exc:
                return self._send_error_json(str(exc), 500)
        return self._send_error_json("Not found", 404)


def _guess_type(path: str) -> str:
    ext = os.path.splitext(path)[1].lower()
    return {
        ".html": "text/html; charset=utf-8",
        ".css": "text/css; charset=utf-8",
        ".js": "application/javascript; charset=utf-8",
        ".json": "application/json; charset=utf-8",
        ".svg": "image/svg+xml",
        ".png": "image/png",
        ".ico": "image/x-icon",
    }.get(ext, "application/octet-stream")


# --------------------------------------------------------------------------
# Entry point
# --------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="RalphMan web UI")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--root", default=None,
                        help="Workspace root to manage "
                             "(default: the directory containing ralphman).")
    parser.add_argument("--instance", default=None,
                        help="Instance name; suffixes the pid/log/settings "
                             "files so multiple servers can run side by side.")
    parser.add_argument("--data-dir", default=None,
                        help="Data directory for pid/log/settings/chat "
                             "files (default: ralphman/data). Useful for "
                             "throwaway smoke-test instances.")
    args = parser.parse_args()
    configure(root=args.root, instance=args.instance, data_dir=args.data_dir)

    ensure_goals_dir()
    # Crash recovery: any card left in wip died with the previous server
    # process; move it to failed so state never silently rots.
    get_scheduler().recover()
    # Start the log exporter alongside the scheduler: it mirrors goal
    # database events out to the .ralph tree in the background.
    get_log_exporter().start()
    ThreadingHTTPServer.daemon_threads = True
    server = ThreadingHTTPServer((args.host, args.port), RalphManHandler)
    print("RalphMan serving on http://%s:%d" % (args.host, args.port), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("RalphMan shutting down.", flush=True)
    finally:
        shutdown_all()


if __name__ == "__main__":
    main()
