"""Paths - workspace/data path constants, the lazy stores, and configure().

Section extracted from ``server.py``. Owns every
module-level path constant, the lazily built stores (chat, settings,
board), the in-server scheduler/log-exporter slots, and ``configure()``
which recomputes them all. Other modules read these values through
``paths`` (attribute access, so ``configure()`` is always honoured).
"""

from __future__ import annotations

import os
import sys

import settings as loop_settings
from ralphman import board as board_module
from ralphman import source_root
from chats import ChatStore

APP_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(APP_DIR, "static")
ROOT_DIR = os.path.dirname(APP_DIR)          # workspace directory root (the checkout lives here)
# Root for the per-feature git worktrees (Phase 5 feature worktrees):
# the directory the coordinator creates feature worktrees under. It is
# workspace-local next to the source checkout (resolve_worktree_root()
# resolves the source root — never the dist artifact the server may
# run from), not shared between workspaces, so each server instance
# gets its own worktrees by default. configure() recomputes it like
# the other location-derived constants.
WORKTREE_ROOT_DIR = os.path.join(ROOT_DIR, ".worktrees")
DATA_DIR = os.path.join(APP_DIR, "data")
# The goal-log export tree (the Logs view): run folders mirrored out of
# the goal databases by the log exporter. It lives in the data dir, not
# next to the source checkout (decision 10): run artifacts belong to the
# workspace's data location, so two checkouts sharing a data dir export
# into the same tree and relocating the checkout never orphans history.
# ``configure()`` recomputes it alongside the other data-dir files.
RUNS_DIR = os.path.join(DATA_DIR, ".ralph")
# The server's structured log file: written by the
# RotatingFileHandler installed in ``logging_setup.setup_logging()``.
# ``configure()`` recomputes it alongside the other data-dir files.
# Computed with the default (no-instance) suffix so the import-time
# value matches what configure() would recompute with no arguments;
# SERVER_LOG is resolved at call time by logging_setup.setup_logging().
SERVER_LOG = os.path.join(DATA_DIR,
                          "server%s.log" % loop_settings.instance_suffix(None))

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
# abstraction. Like the other stores it is built lazily (see
# get_board_store()); configure() only recomputes the path and clears
# the store so a reconfigured server resolves the new target on demand.
# Computed with the default (no-instance) suffix so the import-time
# value matches what configure() would recompute with no arguments.
# Instancing contract: the board, chat, settings, and server-log files
# carry the --instance suffix; goal databases (goals/goal-<card_id>.db)
# deliberately do NOT — card IDs are globally unique, so per-card goal
# files cannot collide across instances sharing a data dir.
BOARD_DB_FILE = os.path.join(DATA_DIR, "board.db")
board_store = None

# Test-only journal-mode seam remembered by configure() and forwarded
# to the lazily built stores (see get_board_store()). None — the
# production default — keeps WAL. Production never sets it; tests
# configure() with e.g. "OFF" so throwaway databases skip the WAL
# close-time checkpoint.
chat_journal_mode = None
board_journal_mode = None

# The in-server scheduler thread. Built lazily by
# get_scheduler(); configure() stops any running instance first.
scheduler = None

# The in-server feature coordinator. Built lazily by
# scheduler_service.get_coordinator(); configure() stops any running
# instance first. The coordinator's hooks are wired onto the scheduler
# when both are built.
coordinator = None

# The in-server log exporter thread: mirrors goal-database
# events out to the .ralph tree. Started/stopped with the server.
log_exporter = None

# The in-server watch dispatcher: the consumer thread that
# evaluates pending watch subscriptions and fires them per chat.
# Built lazily by scheduler_service.get_watch_dispatcher();
# configure() stops any running instance first.
watch_dispatcher = None

# The in-server chat consumer: the consumer thread that reads
# ``chat.classify`` jobs off the durable queue and runs the chat
# auto-classifier with bounded retries. Built lazily by
# scheduler_service.get_chat_consumer(); configure() stops any running
# instance first.
chat_consumer = None

# The in-server card-link consumer: the consumer thread that reads
# board creation events off the durable log and persists chat-card
# links for cards created with a chat id. Built lazily by
# scheduler_service.get_card_link_consumer(); configure() stops any
# running instance first.
card_link_consumer = None

# The in-server subagent worker: the dedicated thread that reads
# ``subagent.job`` rows off the durable queue and runs the briefs
# sequentially. Built lazily by scheduler_service.get_subagent_worker();
# configure() stops any running instance first.
subagent_worker = None

# Control-plane workspace registry: the registry store (CRUD over the
# machine's known workspaces). Built lazily by
# registry.routes.get_registry_store() so merely importing this module
# never touches the data directory. The control plane owns NO
# board/chat/goal data; the registry is its only persistent surface.
registry_store = None

# Test-only journal-mode seam for the registry store (see
# tools/support/sqlite_conn.py), forwarded at lazy construction. None — the
# production default — keeps WAL; tests configure() with e.g. "OFF".
registry_journal_mode = None

# The instance launch manager: supervision over the workspace server
# processes this control plane launched (launch / status / stop / pid
# liveness). Built lazily by registry.routes.get_launch_manager() so
# merely importing this module never spawns anything; configure()
# drops the slot because a reconfigured data dir is a new control-plane
# context — the manager keeps no persistent state (running-ness is
# derived from the pid liveness probe), so dropping it never orphans a
# process, it only forgets the handles (the instances keep running).
launch_manager = None

# The consumer liveness watchdog: the dedicated thread that revives
# any registered consumer whose thread died. Built by
# scheduler_service.start_watchdog(); configure() stops any running
# instance first.
consumer_watchdog = None

# The health bus: the in-memory publish/subscribe bus subsystems push
# their health reports onto. Built lazily alongside the aggregator by
# scheduler_service.get_health_aggregator(); configure() clears it so a
# reconfigured server starts with a fresh bus.
health_bus = None

# The health aggregator: subscribes to the health bus and keeps the
# latest report per subsystem in memory (staleness flags included). The
# health endpoint reads only this object. Built lazily by
# scheduler_service.get_health_aggregator(); configure() clears it so a
# reconfigured server starts with a fresh aggregator.
health_aggregator = None


def get_chat_store() -> ChatStore:
    """Return the module-level ChatStore, constructing it on first use.

    Lazy construction keeps ``import paths`` free of side effects: no
    data directory and no catalogue database are created until a chat is
    actually accessed (or ``configure()`` is called). Tests may replace
    ``paths.chat_store`` directly; this function honours that.
    """
    global chat_store
    if chat_store is None:
        chat_store = ChatStore(CHAT_DB_FILE,
                               journal_mode=chat_journal_mode)
    return chat_store


def get_board_store() -> board_module.BoardStore:
    """Return the module-level BoardStore, constructing it on first use.

    Mirrors :func:`get_chat_store`: lazy construction keeps ``import
    paths`` free of side effects, and tests may replace
    ``paths.board_store`` directly; this function honours that.
    """
    global board_store
    if board_store is None:
        board_store = board_module.BoardStore(
            BOARD_DB_FILE, journal_mode=board_journal_mode)
        # Feature deletion must stop a running loop first (decision 14):
        # wire the store's stop hook to the in-server scheduler's cancel
        # mechanism. The scheduler is built lazily (get_scheduler), so
        # the hook resolves it through the scheduler service on demand.
        board_store.stop_hook = _feature_stop_hook
    return board_store


def _feature_stop_hook() -> bool:
    """Board-store stop hook: cancel the scheduler's running loop.

    Resolves the in-server scheduler through the scheduler service
    (built lazily) and signals its cancel event; returns False when no
    scheduler exists (nothing running to cancel). Never raises: the
    deletion path must not be blocked by a missing scheduler.
    """
    try:
        import scheduler_service
        return scheduler_service._stop_current_loop()
    except Exception:  # noqa: BLE001 - deletion must never be blocked
        return False


def get_settings_store() -> loop_settings.SettingsStore:
    """Return the module-level SettingsStore, constructing it on first use.

    Mirrors :func:`get_chat_store`: lazy construction keeps ``import
    paths`` free of side effects, and tests may replace
    ``paths.settings_store`` directly; this function honours that.
    """
    global settings_store
    if settings_store is None:
        settings_store = loop_settings.SettingsStore()
    return settings_store


def configure(root=None, instance=None, data_dir=None,
              journal_mode=None, worktree_root=None,
              lazy_stores=False):
    """Point RalphMan at a workspace directory (and optional instance name).

    Recomputes the module-level path constants. With no arguments the
    defaults are restored (server's parent directory, unsuffixed files),
    so running one server per instance needs no flags at all.

    ``data_dir`` optionally relocates the data directory (pid/log files,
    settings and chat databases). When ``None`` the module default
    ``APP_DIR/data`` is used, exactly as before. Tests pass a temp dir so
    they never write into the real data directory.

    ``worktree_root`` relocates the directory the feature worktrees are
    created under (:data:`WORKTREE_ROOT_DIR`); ``None`` keeps the default
    resolved by :mod:`source_root` (``<source root>/.worktrees`` — the
    source checkout, never a dist artifact). The coordinator's worktree
    hooks read it from here.

    ``journal_mode`` is a test-only seam remembered for the lazily
    built stores (see ``tools/support/sqlite_conn.py``). ``None`` — the
    production default — keeps WAL; tests may pass e.g. ``"OFF"`` so
    throwaway databases skip the WAL close-time checkpoint. Production
    never passes it.

    No board store is built here: the store is constructed lazily by
    :func:`get_board_store` on first use (and fully migrated at that
    point), so configuring a workspace never touches the board database.

    ``lazy_stores`` skips the eager chat-store construction for
    processes that never serve chat/board machinery (the control plane):
    the slot is left ``None`` and :func:`get_chat_store` builds the
    store lazily on first use, exactly like the board store. The default
    (``False``) keeps the server's eager construction, so the migration
    runs at configure time as before.
    """
    global DATA_DIR
    global STATIC_DIR, ROOT_DIR, RUNS_DIR, WORKTREE_ROOT_DIR, INSTANCE
    global SERVER_LOG
    global CHAT_DB_FILE, chat_store, chat_journal_mode
    global settings_store
    global registry_store, registry_journal_mode
    global launch_manager
    global BOARD_DB_FILE, board_store, board_journal_mode
    global scheduler, coordinator, log_exporter
    global watch_dispatcher, chat_consumer
    global card_link_consumer, subagent_worker
    global health_bus, health_aggregator
    # Recompute the location-derived constants from APP_DIR so they
    # always follow it (in production APP_DIR never changes, so this is
    # a no-op; a relocated tree gets consistent values from the first
    # configure() call onwards).
    STATIC_DIR = os.path.join(APP_DIR, "static")
    DATA_DIR = os.path.abspath(data_dir) if data_dir else os.path.join(APP_DIR, "data")
    ROOT_DIR = os.path.abspath(root) if root else os.path.dirname(APP_DIR)
    # The export tree follows the data dir, not the source root: after
    # the DATA_DIR makedirs below guarantees the parent exists, the tree
    # itself is materialized so the Logs view always has a root to list
    # even before the exporter's first pass.
    RUNS_DIR = os.path.join(DATA_DIR, ".ralph")
    # The whole decision lives in source_root.resolve_worktree_root:
    # explicit relocation (the server's --worktree-root flag) wins; the
    # default anchors at the resolved source checkout — never the dist
    # artifact a server may run from.
    WORKTREE_ROOT_DIR = source_root.resolve_worktree_root(worktree_root)
    INSTANCE = instance
    suffix = loop_settings.instance_suffix(instance)
    os.makedirs(DATA_DIR, exist_ok=True)
    os.makedirs(RUNS_DIR, exist_ok=True)
    SERVER_LOG = os.path.join(DATA_DIR, "server%s.log" % suffix)
    CHAT_DB_FILE = os.path.join(DATA_DIR, "chats%s.db" % suffix)
    # Close the previous store's cached per-chat connections before
    # replacing it, so reconfiguring does not leak SQLite handles.
    if chat_store is not None:
        chat_store.close()
    if lazy_stores:
        # The control plane never serves chat: leave the slot unset so
        # the catalogue database is not created by configure(); the
        # lazy get_chat_store() builds it on first use if ever reached.
        chat_store = None
    else:
        chat_store = ChatStore(CHAT_DB_FILE, journal_mode=journal_mode)
    chat_journal_mode = journal_mode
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
    # Stop the coordinator before repointing the board store: it reads
    # the store to watch feature state, and its cancel event halts its
    # housekeeping passes cleanly.
    if coordinator is not None:
        coordinator.stop()
    coordinator = None
    # Drop the old store's stop hook: it resolves the scheduler through
    # this module, and the hook must not outlive the store it guards.
    if board_store is not None:
        board_store.stop_hook = None
    # Stop the exporter before repointing the board store: it reads the
    # store to enumerate goal databases, and its final flush should land
    # against the old target root.
    if log_exporter is not None:
        log_exporter.stop()
    log_exporter = None
    # Stop the watch dispatcher before repointing the board store: it
    # reads the store to evaluate subscriptions, and its consumer
    # thread must not outlive the store it watches.
    if watch_dispatcher is not None:
        watch_dispatcher.stop()
    watch_dispatcher = None
    # Stop the chat consumer before repointing the chat store:
    # it reads the store to classify chats, and its consumer thread must
    # not outlive the store it watches.
    if chat_consumer is not None:
        chat_consumer.stop()
    chat_consumer = None
    # Stop the subagent worker before repointing the chat store: it
    # runs briefs against the store (and cancels its in-flight run),
    # and its thread must not outlive the store it reads.
    if subagent_worker is not None:
        subagent_worker.stop()
    subagent_worker = None
    # Stop the card-link consumer before repointing the chat store:
    # it verifies chats against the store before writing links, and
    # its consumer thread must not outlive the store it watches.
    if card_link_consumer is not None:
        card_link_consumer.stop()
    card_link_consumer = None
    # Stop the browser heartbeat ticker before dropping the bus: it
    # reads paths.scheduler lazily and publishes onto paths.health_bus,
    # and its thread must not outlive the data dir it serves.
    try:
        import scheduler_service
        scheduler_service.stop_browser_heartbeat()
    except Exception:  # noqa: BLE001 - reconfigure must always succeed
        import logging
        logging.getLogger(__name__).debug(
            "browser heartbeat stop during configure failed",
            exc_info=True)
    # Drop the health aggregator and its bus: they hold no threads and
    # no resources, but the snapshot must not outlive the bus it
    # subscribed to.
    health_aggregator = None
    health_bus = None
    # Drop the registry store before repointing the data dir: the
    # registry database lives inside the data dir, so the new target
    # gets its own store on next access (lazy construction).
    registry_store = None
    registry_journal_mode = journal_mode
    # Drop the launch manager before repointing the data dir: its
    # launcher logs live inside the data dir, so the new target gets a
    # fresh manager on next access (lazy construction).
    launch_manager = None
    # The board catalogue carries the instance suffix like the chat,
    # settings, and server-log files; goal databases stay unsuffixed
    # (see the BOARD_DB_FILE comment above).
    BOARD_DB_FILE = os.path.join(DATA_DIR, "board%s.db" % suffix)
    # No board store is built here: get_board_store() constructs it
    # lazily on first use (migrating at that point), so configure()
    # never touches the board database. Clearing the slot drops the
    # previous target's store; the test-only journal-mode seam is
    # remembered for the lazily built stores.
    board_store = None
    board_journal_mode = journal_mode

# --------------------------------------------------------------------------
# Bare-import alias (both roots are on sys.path: ``src/`` and ``src/ralphman/``).
# --------------------------------------------------------------------------
#
# ``ralphman.paths`` and a bare ``import paths`` are otherwise two
# distinct module objects, each with its own module-level path
# constants and lazy store slots: a test that configures one identity
# while production (``board_api``, ``chat_api``) reads the other would
# serve requests against the wrong data dir (or the real one). Alias
# the two names to the same module object so ``configure()`` and every
# lazily built store stay single per process, mirroring the ``board``,
# ``events``, ``events_log``, and ``migrations`` packages' aliasing.
_self = sys.modules[__name__]
if _self.__name__ == "ralphman.paths":
    # Loaded as ``ralphman.paths``: alias the bare name to the same
    # object. ``setdefault`` so a bare ``paths`` module already loaded
    # first is never replaced. The alias finder's qualified load may
    # have registered the bare name as a mid-load placeholder (same
    # object); ``setdefault`` keeps the qualified object there — the
    # finder replaces it when it completes.
    sys.modules.setdefault("paths", _self)
elif _self.__name__ == "paths":
    # Loaded bare (``ralphman/`` on sys.path). The import machinery has
    # already registered ``ralphman.paths`` in ``sys.modules`` before
    # this module's code runs (the parent attribute import happens
    # first), so a plain ``not in`` guard can never fire; check whether
    # the registered entry is *this* module instead. It is not (the
    # parent import executed this same file under the qualified name
    # and stored that separate object), so replace it with the bare
    # module — every later ``from ralphman import paths`` binds this
    # object, keeping the path constants and store slots single.
    sys.modules["ralphman.paths"] = _self
    _pkg = sys.modules.get("ralphman")
    if _pkg is not None and getattr(_pkg, "paths", None) is not _self:
        _pkg.paths = _self
