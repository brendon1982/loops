"""Lazily built service threads: scheduler, coordinator, consumers.

Extracted from the ``scheduler_service`` module (file-size split): the
module-level singletons (scheduler, coordinator, pipeline consumer,
chat consumer, watch dispatcher, log exporter), their start helpers,
the coordinator hook wiring, and the board-store stop hook.
"""

from __future__ import annotations

import paths

# The card runner lives in the loop_runner submodule; imported lazily
# inside ``get_scheduler`` below would also work, but a direct import is
# safe because loop_runner does not import this module.
from .loop_runner import _run_card_loop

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
