"""Scheduler wiring (in-server thread, goal 03).

Section extracted from ``server.py`` (goal 11 refactor): the loop
settings builder, the production card-loop runner, the lazily built
scheduler/log-exporter threads, and the scheduler start/stop/status
helpers. Path/store access goes through ``paths``.
"""

from __future__ import annotations

import os
import threading

import paths

try:
    from ralphman import chat_consumer as chat_consumer_module
    from ralphman import coordinator as coordinator_module
    from ralphman import log_exporter as log_exporter_module
    from ralphman import pipeline_consumer as pipeline_consumer_module
    from ralphman import scheduler as scheduler_module
    from ralphman import watch_dispatcher as watch_dispatcher_module
except ImportError:  # running with ralphman/ itself on sys.path (server)
    import chat_consumer as chat_consumer_module
    import coordinator as coordinator_module
    import log_exporter as log_exporter_module
    import pipeline_consumer as pipeline_consumer_module
    import scheduler as scheduler_module
    import watch_dispatcher as watch_dispatcher_module


def resolve_loop_instructions(board_path: str = None) -> str:
    """Resolve the loop's instruction text: workspace DB -> settings -> default.

    The single resolution point for the loop prompt, so a later
    workspace-settings layer can slot in as
    ``workspace value ?? global value ?? default`` without touching the
    engine:

    1. the board database's ``loop_config`` row (the workspace layer);
    2. the global ``loopPrompt`` setting;
    3. ``shared.prompts.DEFAULT_PROMPT`` (the engine default).

    A missing/unreadable database or row simply falls through to the next
    layer; the resolution must never fail the loop.
    """
    from shared.prompts import DEFAULT_PROMPT

    if board_path is None:
        try:
            import paths
            board_path = paths.BOARD_DB_FILE
        except Exception:  # noqa: BLE001 - fall through to the defaults
            board_path = None
    if board_path:
        try:
            from tools import sqlite_conn
            with sqlite_conn.connection(board_path, mode="reader") as conn:
                row = conn.execute(
                    "SELECT prompt FROM loop_config WHERE id = 1"
                ).fetchone()
            if row and str(row[0] or "").strip():
                return str(row[0])
        except Exception:  # noqa: BLE001 - the DB layer is optional
            pass
    try:
        import chat_api
        prompt = str(chat_api.get_settings().get("loopPrompt") or "").strip()
        if prompt:
            return prompt
    except Exception:  # noqa: BLE001 - the settings layer is optional
        pass
    return DEFAULT_PROMPT


def _build_loop_settings() -> "ralphman.loop.settings.Settings":
    """Build a ralphman.loop Settings from the current settings store.

    The API key follows the same convention as ``ralph/main.py``:
    ``RALPH_API_KEY`` or ``OPENAI_API_KEY`` from the environment.
    """
    from ralphman.loop.settings import Settings

    import chat_api
    data = chat_api.get_settings()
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
        search_skip_dirs=list(data["searchSkipDirs"]),
        search_context_lines=int(data["searchContextLines"]),
        search_max_matches=int(data["searchMaxMatches"]),
        search_line_max_chars=int(data["searchLineMaxChars"]),
        progress_limit=int(data["progressPromptLimit"]),
        prompt_files=list(data["promptFiles"]),
        prompt_file_limit=int(data["promptFileLimit"]),
        project_guidance_hint=data["projectGuidanceHint"],
        interval=float(data["interval"]),
        board_path=paths.BOARD_DB_FILE,
    )


def _run_card_loop(card: dict, cancel_event: threading.Event):
    """Production loop runner: run the v2 loop engine for one card.

    Called by the scheduler on its worker thread. The card's goal text
    comes from its goal database; events go to the goal database via
    :class:`ralphman.loop.sinks.SqliteEventSink`. Returns a
    :class:`ralphman.loop.engine.LoopResult`.
    """
    from ralphman.loop.engine import run_loop
    from ralphman.loop.progress_store import ProgressStore
    from ralphman.loop.sinks import SqliteEventSink
    from tools import sqlite_conn

    goal_db = card.get("goal_db")
    if not goal_db or not os.path.isfile(goal_db):
        from ralphman.loop.engine import LoopResult
        return LoopResult("failed", error="goal database not found: %s"
                          % (goal_db or "<none>"))
    conn = sqlite_conn.connect(goal_db, mode="reader")
    try:
        row = conn.execute(
            "SELECT title, body, prompt FROM goal WHERE id = 1").fetchone()
    finally:
        conn.close()
    goal_text = ""
    if row:
        goal_text = "\n\n".join(part for part in row if part)
    sink = SqliteEventSink(goal_db)
    progress_store = ProgressStore(goal_db)
    shell, shell_kind, shell_label = _detect_chat_shell()
    return run_loop(
        goal_text=goal_text,
        workspace=paths.ROOT_DIR,
        sink=sink,
        settings=_build_loop_settings(),
        cancel_event=cancel_event,
        shell=shell,
        shell_kind=shell_kind,
        shell_label=shell_label,
        instructions=resolve_loop_instructions(paths.BOARD_DB_FILE),
        progress_store=progress_store,
    )


def get_scheduler() -> scheduler_module.Scheduler:
    """Return the module-level Scheduler, constructing it on first use.

    The scheduler is a daemon thread inside this process (never a
    subprocess), wired with the real board store and the v2 loop
    runner. Tests may replace ``paths.scheduler`` directly.

    When the feature coordinator (goal 14) exists, the scheduler's
    coordinator hooks are (re)wired onto it: rollup detection and
    attention flagging run inline on the scheduler thread, and the
    coordinator's eligibility/ordering hooks gate the todo scan.
    """
    if paths.scheduler is None:
        store = paths.get_board_store()
        # Wire the store's feature-deletion stop hook to the scheduler's
        # cancel mechanism: deleting a feature with a running (wip) child
        # card signals the loop's cancel event before its rows are removed
        # (see BoardStore.delete_feature).
        store.stop_hook = _stop_current_loop
        paths.scheduler = scheduler_module.Scheduler(store, _run_card_loop)
    _wire_coordinator_hooks(paths.scheduler)
    return paths.scheduler


def get_coordinator() -> coordinator_module.Coordinator:
    """Return the module-level Coordinator, constructing it on first use.

    The coordinator is the feature-lifecycle brain (goal 14): a daemon
    thread inside this process whose hooks are wired onto the
    scheduler. Building it also builds the scheduler (the hooks need
    it), so the two are always consistent. Tests may replace
    ``paths.coordinator`` directly.
    """
    if paths.coordinator is None:
        store = paths.get_board_store()
        paths.coordinator = coordinator_module.Coordinator(
            store, board_path=paths.BOARD_DB_FILE,
            workspace=paths.ROOT_DIR,
            # Goal 29 backstop: the housekeeping loop also sweeps the
            # watch dispatcher's pending subscriptions, so transitions
            # that bypassed the hooks still fire.
            watch_sweep=get_watch_dispatcher().sweep)
    get_scheduler()  # ensures the scheduler exists and the hooks are wired
    return paths.coordinator


def get_pipeline_consumer() -> pipeline_consumer_module.PipelineConsumer:
    """Return the module-level PipelineConsumer, constructing it on first use.

    The consumer is the goal 32 handoff: a daemon thread inside this
    process reading ``feature.reviewable`` events off the durable queue
    and running the review pipelines off the scheduler thread. It is
    built against the module-level coordinator (tests may replace
    ``paths.coordinator`` before the first call, or replace
    ``paths.pipeline_consumer`` directly).
    """
    if paths.pipeline_consumer is None:
        paths.pipeline_consumer = pipeline_consumer_module.PipelineConsumer(
            get_coordinator())
    return paths.pipeline_consumer


def _start_pipeline_consumer() -> None:
    """Start the pipeline consumer's thread (idempotent).

    Called from ``system_start`` alongside the scheduler and the
    coordinator: the handoff is the primary pipeline trigger, so the
    consumer thread runs whenever the system runs.
    """
    get_pipeline_consumer().start()


def get_chat_consumer() -> chat_consumer_module.ChatConsumer:
    """Return the module-level ChatConsumer, constructing it on first use.

    The consumer is the goal 34 handoff: a daemon thread inside this
    process reading ``chat.classify`` jobs off the durable queue and
    running the chat auto-classifier with bounded retries. It is built
    against the module-level chat store (tests may replace
    ``paths.chat_store`` before the first call, or replace
    ``paths.chat_consumer`` directly).
    """
    if paths.chat_consumer is None:
        paths.chat_consumer = chat_consumer_module.ChatConsumer(
            paths.get_chat_store())
    return paths.chat_consumer


def _start_chat_consumer() -> None:
    """Start the chat consumer's thread (idempotent).

    Called from ``system_start`` alongside the scheduler and the
    coordinator: classification is a durable queued job (goal 34), so
    the consumer thread runs whenever the system runs.
    """
    get_chat_consumer().start()


def get_watch_dispatcher() -> watch_dispatcher_module.WatchDispatcher:
    """Return the module-level WatchDispatcher, constructing it on first use.

    The dispatcher is the consumer side of the watch machinery
    (goal 29): a daemon thread inside this process reading the durable
    event queue and firing pending watch subscriptions per chat. Tests
    may replace ``paths.watch_dispatcher`` directly.
    """
    if paths.watch_dispatcher is None:
        paths.watch_dispatcher = watch_dispatcher_module.WatchDispatcher(
            paths.get_board_store(), paths.get_chat_store())
    return paths.watch_dispatcher


def _start_watch_dispatcher() -> None:
    """Start the watch dispatcher's consumer thread (idempotent).

    Called from ``system_start`` alongside the scheduler and the
    coordinator: the hook path is the primary firing mechanism, so the
    consumer thread runs whenever the system runs.
    """
    get_watch_dispatcher().start()


def _wire_coordinator_hooks(scheduler) -> None:
    """Wire the coordinator's hooks onto the scheduler (idempotent).

    The scheduler stays feature-agnostic: it only calls the injected
    hooks. When no coordinator exists yet the hooks stay None (the
    scheduler behaves exactly as before — plain cards keep working).
    """
    coordinator = paths.coordinator
    if coordinator is None:
        return
    scheduler.on_card_done = coordinator.on_card_done
    scheduler.on_card_failed = coordinator.on_card_failed
    scheduler.eligibility = coordinator.card_eligible
    scheduler.order_key = coordinator.feature_order_key


def _stop_current_loop() -> bool:
    """Signal the in-server scheduler's running loop to cancel.

    Used as the board store's ``stop_hook``: returns True when a loop
    was running. Safe when no scheduler exists yet (nothing to cancel).
    """
    scheduler = paths.scheduler
    if scheduler is None:
        return False
    return scheduler.stop_current()


def get_log_exporter() -> log_exporter_module.LogExporter:
    """Return the module-level LogExporter, constructing it on first use.

    The exporter is a daemon thread inside this process, wired with the
    real board store and the workspace's ``.ralph`` directory. Tests may
    replace ``paths.log_exporter`` directly.
    """
    if paths.log_exporter is None:
        paths.log_exporter = log_exporter_module.LogExporter(
            paths.get_board_store(), target_root=paths.RUNS_DIR)
    return paths.log_exporter


def scheduler_status() -> dict:
    """Scheduler status for the goal 04 API: running? current card?

    Also reports ``blockedCards``: the todo cards whose ``depends_on``
    links are not all satisfied, each with its unmet dependencies (so
    the UI and tools can see why the scheduler is idle), and the
    feature coordinator's state (goal 14): ``coordinator`` with its
    ``running`` flag and the feature whose pipeline run is in flight.
    """
    sched = get_scheduler()
    return {
        "running": sched.is_running,
        "currentCardId": sched.current_card_id,
        "blockedCards": _blocked_cards_payload(sched.store),
        "coordinator": coordinator_status_payload(),
    }


def coordinator_status_payload() -> dict:
    """Serialise the coordinator's state for the status API.

    Degrades to a stopped payload when no coordinator exists (the
    status endpoint must never fail because of the coordinator).
    """
    coordinator = paths.coordinator
    if coordinator is None:
        return {"running": False, "currentFeatureId": None}
    return {
        "running": coordinator.is_running,
        "currentFeatureId": coordinator.current_feature_id,
    }


def _blocked_cards_payload(store) -> list:
    """Serialise ``store.blocked_cards()`` for the status API.

    Degrades to an empty list when the store cannot be read (the status
    endpoint must never fail because of the blocked-card scan).
    """
    try:
        return [
            {
                "id": card["id"],
                "title": card["title"],
                "position": card["position"],
                "blockedBy": card["blocked_by"],
            }
            for card in store.blocked_cards()
        ]
    except Exception:  # noqa: BLE001 - status must stay readable
        return []


def scheduler_start() -> tuple[bool, str]:
    """Start the scheduler thread. Returns (ok, message)."""
    import board_api

    sched = get_scheduler()
    if sched.is_running:
        return False, "Scheduler is already running."
    sched.recover()
    sched.start()
    board_api._publish_board("scheduler_status",
                             {"running": True, "currentCardId": None})
    return True, "Scheduler started."


def scheduler_stop() -> tuple[bool, str]:
    """Stop the scheduler (cancelling any running loop). (ok, message)."""
    import board_api

    sched = paths.scheduler
    if sched is None or not sched.is_running:
        return False, "Scheduler is not running."
    sched.stop()
    board_api._publish_board("scheduler_status",
                             {"running": False, "currentCardId": None})
    return True, "Scheduler stopped."


def scheduler_stop_current() -> tuple[bool, str]:
    """Stop the currently running loop; the scheduler keeps running."""
    sched = paths.scheduler
    if sched is None or not sched.is_running:
        return False, "Scheduler is not running."
    if not sched.stop_current():
        return False, "No loop is running."
    return True, "Loop stop requested."


# -- feature coordinator control (goal 14) -----------------------------------
#
# The coordinator is wired like the scheduler (a daemon thread in this
# process, lazily built, stopped by configure()/shutdown_all). The
# system-level start/stop below is what the UI's single "Start work /
# Stop work" button calls; the individual coordinator endpoints remain
# for finer control but are not surfaced as separate UI switches.


def coordinator_start() -> tuple[bool, str]:
    """Start the coordinator thread. Returns (ok, message).

    The coordinator resumes watching feature state: rollup detection,
    pipeline triggering, materialization, and the attention-flag
    refresh. Crash recovery of stale ``reviewing`` features runs first
    (the same contract as the scheduler's recovery).
    """
    import board_api

    coord = get_coordinator()
    if coord.is_running:
        return False, "Coordinator is already running."
    coord.recover()
    coord.start()
    board_api._publish_board("coordinator_status", coordinator_status_payload())
    return True, "Coordinator started."


def coordinator_stop() -> tuple[bool, str]:
    """Stop the coordinator (cancelling any in-flight pipeline). (ok, msg).

    Goal loops keep running: the scheduler is independent. A stopped
    coordinator does no rollup detection, no pipeline triggering, and
    no materialization.
    """
    import board_api

    coord = paths.coordinator
    if coord is None or not coord.is_running:
        return False, "Coordinator is not running."
    coord.stop()
    board_api._publish_board("coordinator_status",
                             {"running": False, "currentFeatureId": None})
    return True, "Coordinator stopped."


def system_start() -> tuple[bool, str]:
    """Start the goal scheduler and the coordinator together.

    The UI's single "Start work" action: the user never reasons about
    individual components. Returns (ok, message); a component that is
    already running is not an error (the call is idempotent).
    """
    messages = []
    sched = get_scheduler()
    if sched.is_running:
        messages.append("Scheduler already running.")
    else:
        sched.recover()
        sched.start()
        messages.append("Scheduler started.")
    coord = get_coordinator()
    if coord.is_running:
        messages.append("Coordinator already running.")
    else:
        coord.recover()
        coord.start()
        messages.append("Coordinator started.")
    # Goal 32: the pipeline consumer's thread runs whenever the system
    # runs — it is the primary pipeline trigger (the durable handoff).
    _start_pipeline_consumer()
    # Goal 29: the watch dispatcher's consumer thread runs whenever the
    # system runs (the hook path is the primary firing mechanism).
    _start_watch_dispatcher()
    # Goal 34: the chat consumer's thread runs whenever the system runs
    # — chat classification is a durable queued job with retry.
    _start_chat_consumer()
    import board_api
    board_api._publish_board("scheduler_status", scheduler_status())
    return True, " ".join(messages)


def system_stop() -> tuple[bool, str]:
    """Stop the goal scheduler and the coordinator together.

    The UI's single "Stop work" action. Stopping the scheduler cancels
    any running loop; stopping the coordinator cancels any in-flight
    pipeline run. Both are safe when already stopped.
    """
    messages = []
    sched = paths.scheduler
    if sched is not None and sched.is_running:
        sched.stop()
        messages.append("Scheduler stopped.")
    else:
        messages.append("Scheduler not running.")
    coord = paths.coordinator
    if coord is not None and coord.is_running:
        coord.stop()
        messages.append("Coordinator stopped.")
    else:
        messages.append("Coordinator not running.")
    # Goal 32: the pipeline consumer thread is stopped with the system
    # (an in-flight run finishes first — the thread checks the stop
    # event between events; the coordinator's cancel event stops any
    # in-flight pipeline through its own stop()).
    consumer = paths.pipeline_consumer
    if consumer is not None and consumer.is_running:
        consumer.stop()
        messages.append("Pipeline consumer stopped.")
    # Goal 34: the chat consumer thread is stopped with the system (an
    # in-flight classification finishes first — the thread checks the
    # stop event between events).
    chat_consumer = paths.chat_consumer
    if chat_consumer is not None and chat_consumer.is_running:
        chat_consumer.stop()
        messages.append("Chat consumer stopped.")
    # Goal 29: the dispatcher's sweep backstop lives in the
    # coordinator's housekeeping loop, so stopping the coordinator
    # stops the sweep too; the consumer thread is left running (it is
    # cheap and idempotent — the sweep is the backstop, not the path).
    import board_api
    board_api._publish_board("scheduler_status", scheduler_status())
    return True, " ".join(messages)


def system_status() -> dict:
    """Combined scheduler + coordinator status for the system endpoints."""
    return {
        "scheduler": scheduler_status(),
        "coordinator": coordinator_status_payload(),
    }


def _detect_chat_shell():
    """Detect the shell the same way the Ralph loop does."""
    from tools.run_command import detect_shell
    return detect_shell()
