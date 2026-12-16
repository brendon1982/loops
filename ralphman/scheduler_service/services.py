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
    from ralphman import consumer_watchdog
    from ralphman import coordinator as coordinator_module
    from ralphman import log_exporter as log_exporter_module
    from ralphman import pipeline_consumer as pipeline_consumer_module
    from ralphman import scheduler as scheduler_module
    from ralphman import watch_dispatcher as watch_dispatcher_module
except ImportError:  # running with ralphman/ itself on sys.path (server)
    import chat_consumer as chat_consumer_module
    # The watchdog registry lives in ``ralphman.consumer_watchdog``;
    # import it through the package name so the server path and the
    # test path share ONE registry (a bare import would fork it).
    import os as _os
    import sys as _sys
    _pkg_root = _os.path.dirname(_os.path.dirname(
        _os.path.abspath(__file__)))
    if _pkg_root not in _sys.path:
        _sys.path.insert(0, _pkg_root)
    from ralphman import consumer_watchdog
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

    When the feature coordinator exists, the scheduler's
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
        # The scheduler publishes its per-pass health heartbeat onto
        # the health bus (built lazily alongside the aggregator).
        get_health_aggregator()
        paths.scheduler = scheduler_module.Scheduler(
            store, _run_card_loop, health_bus=paths.health_bus)
    _wire_browser_maintenance(paths.scheduler)
    _wire_coordinator_hooks(paths.scheduler)
    return paths.scheduler


def _wire_browser_maintenance(scheduler) -> None:
    """Install the browser reaper tick as the scheduler's per-pass hook.

    The hook runs on the scheduler thread inside the existing host
    loop (no new thread): it rate-limits the pool/manager reaping to
    the maintenance interval and publishes the browser subsystem's
    health heartbeat onto the health bus. No browser state is built
    here — the runtime stays lazy, built on first tool use.
    """
    if scheduler.maintenance_hook is not None:
        return
    try:
        from ralphman.browser.maintenance import BrowserHostMaintenance
    except ImportError:  # running with ralphman/ itself on sys.path
        try:
            from browser.maintenance import BrowserHostMaintenance
        except ImportError:
            import logging
            logging.getLogger(__name__).warning(
                "browser maintenance unavailable; skipping reaper wiring",
                exc_info=True)
            return
    scheduler.maintenance_hook = BrowserHostMaintenance(
        health_bus=paths.health_bus)


def get_coordinator() -> coordinator_module.Coordinator:
    """Return the module-level Coordinator, constructing it on first use.

    The coordinator is the feature-lifecycle brain: a daemon
    thread inside this process whose hooks are wired onto the
    scheduler. Building it also builds the scheduler (the hooks need
    it), so the two are always consistent. Tests may replace
    ``paths.coordinator`` directly.
    """
    if paths.coordinator is None:
        store = paths.get_board_store()
        # The coordinator publishes its per-pass health heartbeat onto
        # the health bus (built lazily alongside the aggregator).
        get_health_aggregator()
        paths.coordinator = coordinator_module.Coordinator(
            store, board_path=paths.BOARD_DB_FILE,
            workspace=paths.ROOT_DIR,
            # Backstop: the housekeeping loop also sweeps the
            # watch dispatcher's pending subscriptions, so transitions
            # that bypassed the hooks still fire.
            watch_sweep=get_watch_dispatcher().sweep,
            health_bus=paths.health_bus)
    get_scheduler()  # ensures the scheduler exists and the hooks are wired
    return paths.coordinator


def get_pipeline_consumer() -> pipeline_consumer_module.PipelineConsumer:
    """Return the module-level PipelineConsumer, constructing it on first use.

    The consumer is the handoff: a daemon thread inside this
    process reading ``feature.reviewable`` events off the durable queue
    and running the review pipelines off the scheduler thread. It is
    built against the module-level coordinator (tests may replace
    ``paths.coordinator`` before the first call, or replace
    ``paths.pipeline_consumer`` directly).
    """
    if paths.pipeline_consumer is None:
        # The consumer publishes its per-pass health heartbeat onto
        # the health bus (built lazily alongside the aggregator).
        get_health_aggregator()
        paths.pipeline_consumer = pipeline_consumer_module.PipelineConsumer(
            get_coordinator(), health_bus=paths.health_bus)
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

    The consumer is the handoff: a daemon thread inside this
    process reading ``chat.classify`` jobs off the durable queue and
    running the chat auto-classifier with bounded retries. It is built
    against the module-level chat store (tests may replace
    ``paths.chat_store`` before the first call, or replace
    ``paths.chat_consumer`` directly).
    """
    if paths.chat_consumer is None:
        # The consumer publishes its per-pass health heartbeat onto
        # the health bus (built lazily alongside the aggregator).
        get_health_aggregator()
        paths.chat_consumer = chat_consumer_module.ChatConsumer(
            paths.get_chat_store(), health_bus=paths.health_bus)
    return paths.chat_consumer


def _start_chat_consumer() -> None:
    """Start the chat consumer's thread (idempotent).

    Called from ``system_start`` alongside the scheduler and the
    coordinator: classification is a durable queued job, so
    the consumer thread runs whenever the system runs.
    """
    get_chat_consumer().start()


def get_watch_dispatcher() -> watch_dispatcher_module.WatchDispatcher:
    """Return the module-level WatchDispatcher, constructing it on first use.

    The dispatcher is the consumer side of the watch machinery:
    a daemon thread inside this process reading the durable
    event queue and firing pending watch subscriptions per chat. Tests
    may replace ``paths.watch_dispatcher`` directly.
    """
    if paths.watch_dispatcher is None:
        # The dispatcher publishes its per-pass health heartbeat onto
        # the health bus (built lazily alongside the aggregator).
        get_health_aggregator()
        paths.watch_dispatcher = watch_dispatcher_module.WatchDispatcher(
            paths.get_board_store(), paths.get_chat_store(),
            health_bus=paths.health_bus)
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
    scheduler still schedules cards; it just has no feature-level
    eligibility or ordering input).
    """
    coordinator = paths.coordinator
    if coordinator is None:
        return
    scheduler.on_card_done = coordinator.on_card_done
    scheduler.on_card_failed = coordinator.on_card_failed
    scheduler.eligibility = coordinator.card_eligible
    scheduler.order_key = coordinator.feature_order_key
    scheduler.queue_blocked = coordinator.queue_blocked


def _stop_current_loop() -> bool:
    """Signal the in-server scheduler's running loop to cancel.

    Used as the board store's ``stop_hook``: returns True when a loop
    was running. Safe when no scheduler exists yet (nothing to cancel).
    """
    scheduler = paths.scheduler
    if scheduler is None:
        return False
    return scheduler.stop_current()


def start_watchdog() -> consumer_watchdog.ConsumerWatchdog:
    """Start the consumer liveness watchdog thread (idempotent).

    The watchdog is a :class:`~ralphman.threaded_service.ThreadedService`
    of its own: every :data:`~ralphman.consumer_watchdog.WATCHDOG_INTERVAL`
    seconds it walks the registry of started services and restarts any
    whose thread died without a deliberate stop. Called once at server
    start (``server.main``); the pass itself is exposed as
    :func:`run_watchdog_pass` for the startup hygiene pass. The
    instance is the module-level singleton (``paths.consumer_watchdog``)
    so ``configure()`` and the shutdown drain can stop it.
    """
    if paths.consumer_watchdog is None:
        # The watchdog publishes its per-pass health heartbeat onto
        # the health bus (built lazily alongside the aggregator).
        get_health_aggregator()
        paths.consumer_watchdog = consumer_watchdog.ConsumerWatchdog(
            health_bus=paths.health_bus)
    paths.consumer_watchdog.start()
    return paths.consumer_watchdog


def run_watchdog_pass() -> list:
    """One immediate watchdog pass (startup hygiene).

    Revives any registered consumer whose thread died during a previous
    shutdown race, instead of waiting for the watchdog's first interval.
    """
    return consumer_watchdog.run_watchdog_pass()


def run_stuck_chat_sweep() -> list:
    """One immediate stuck-chat sweep (startup hygiene).

    Recovers chats a dead consumer left stuck (claimed-but-untitled,
    or unclaimed with a lost publish) by releasing the claim and
    re-enqueuing the job. Called once at server start right after the
    startup watchdog pass; the watchdog's timer pass runs it again
    every interval (the sweep is idempotent).
    """
    return consumer_watchdog.run_stuck_chat_sweep()


def get_health_aggregator():
    """Return the module-level HealthAggregator, constructing it on first use.

    The aggregator subscribes to the health bus and keeps the latest
    report per subsystem in memory (with staleness flags). It has no
    thread of its own: it reacts to bus publishes and is read on demand
    by the health endpoint. Tests may replace ``paths.health_aggregator``
    directly.
    """
    if paths.health_aggregator is None:
        try:
            from ralphman.health.aggregator import HealthAggregator
            from ralphman.health.bus import HealthBus
        except ImportError:  # running with ralphman/ itself on sys.path
            from health.aggregator import HealthAggregator
            from health.bus import HealthBus
        if paths.health_bus is None:
            paths.health_bus = HealthBus()
        paths.health_aggregator = HealthAggregator(paths.health_bus)
    return paths.health_aggregator


def get_log_exporter() -> log_exporter_module.LogExporter:
    """Return the module-level LogExporter, constructing it on first use.

    The exporter is a daemon thread inside this process, wired with the
    real board store and the workspace's ``.ralph`` directory. Tests may
    replace ``paths.log_exporter`` directly.
    """
    if paths.log_exporter is None:
        # The exporter publishes its per-pass health heartbeat onto
        # the health bus (built lazily alongside the aggregator).
        get_health_aggregator()
        paths.log_exporter = log_exporter_module.LogExporter(
            paths.get_board_store(), target_root=paths.RUNS_DIR,
            health_bus=paths.health_bus)
    return paths.log_exporter
