"""Lazily built service threads: scheduler, coordinator, consumers.

Extracted from the ``scheduler_service`` module (file-size split): the
module-level singletons (scheduler, coordinator, chat consumer, watch
dispatcher, log exporter), their start helpers, the coordinator hook
wiring, and the board-store stop hook.
"""

from __future__ import annotations

import paths

import os as _os
import sys as _sys

# The process-wide SSE bus lives in one ``events`` module object, but
# ``events`` can be imported under two names in one process: bare
# (``import events`` — the server puts ``ralphman/`` itself on
# ``sys.path``) and package-qualified (``from ralphman import events``
# — the test harnesses, which carry BOTH the repo root and ``ralphman/``
# on ``sys.path``). Each name can fork its own module object and with
# it its own ``bus``, silently splitting publishers (e.g. the health
# bridge) from subscribers (e.g. ``sse.py``).
def _install_events_alias():
    """Force one module object for ``events`` under both import styles.

    The bus can fork when BOTH the repo root and ``ralphman/`` are on
    ``sys.path`` and one style has not imported yet: ``import events``
    and ``from ralphman import events`` each exec their own module
    object, splitting publishers from subscribers. This picks the
    already-loaded module (if any) as canonical, adopts any pre-existing
    fork's bus onto it, and aliases both names to it in ``sys.modules``
    so every later import of either style resolves to one object.
    """
    pkg_root = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
    if pkg_root not in _sys.path:
        _sys.path.insert(0, pkg_root)
    try:
        from ralphman import events as pkg_events
    except ImportError:
        pkg_events = None
    try:
        import events as bare_events
    except ImportError:
        bare_events = None

    # Prefer whichever name was already loaded before this ran; the
    # other style has no prior claim. Fall back to either, else the
    # package style (both names are importable here).
    canonical = None
    for candidate in (_sys.modules.get("events"),
                      _sys.modules.get("ralphman.events")):
        if candidate is not None:
            canonical = candidate
            break
    if canonical is None:
        canonical = pkg_events if pkg_events is not None else bare_events
    if canonical is None:  # pragma: no cover - the events package is next to us
        raise ImportError("cannot import the events bus module")

    # A fork that got loaded before this ran owns the bus the rest of
    # the process may already publish through; adopt it so late
    # subscribers still receive those publishes.
    for other in (pkg_events, bare_events):
        if other is not None and other is not canonical:
            other_bus = getattr(other, "bus", None)
            if other_bus is not None:
                canonical.bus = other_bus

    _sys.modules["events"] = canonical
    _sys.modules["ralphman.events"] = canonical
    pkg = _sys.modules.get("ralphman")
    if pkg is not None:
        pkg.events = canonical
    return canonical


event_bus_module = _install_events_alias()

# The card runner lives in the loop_runner submodule; imported lazily
# inside ``get_scheduler`` below would also work, but a direct import is
# safe because loop_runner does not import this module.
from .loop_runner import _run_card_loop

try:
    from ralphman.consumers import card_link as card_link_consumer_module
    from ralphman.consumers import chat as chat_consumer_module
    from ralphman.consumers import watchdog as consumer_watchdog
    from ralphman import coordinator as coordinator_module
    from ralphman import log_exporter as log_exporter_module
    from ralphman import scheduler as scheduler_module
    from ralphman import watch_dispatcher as watch_dispatcher_module
except ImportError:  # running with ralphman/ itself on sys.path (server)
    from consumers import card_link as card_link_consumer_module
    from consumers import chat as chat_consumer_module
    # The watchdog registry lives in ``ralphman.consumers.watchdog``;
    # import it through the package name so the server path and the
    # test path share ONE registry (a bare import would fork it).
    import os as _os
    import sys as _sys
    _pkg_root = _os.path.dirname(_os.path.dirname(
        _os.path.abspath(__file__)))
    if _pkg_root not in _sys.path:
        _sys.path.insert(0, _pkg_root)
    from ralphman.consumers import watchdog as consumer_watchdog
    import coordinator as coordinator_module
    import log_exporter as log_exporter_module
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
    _wire_coordinator_hooks(paths.scheduler)
    return paths.scheduler


# The module-level browser heartbeat ticker (singleton; None until
# first start). Owns the only driver of the browser reapers and the
# browser health heartbeat — see ralphman/browser/heartbeat.py.
_browser_heartbeat = None


def start_browser_heartbeat():
    """Start the module-level browser heartbeat ticker (idempotent).

    The ticker is a daemon thread of its own (it must not ride the
    scheduler thread — a goal loop starves anything hooked onto it):
    it publishes the ``browser`` subsystem's health heartbeat every
    tick, rate-limits the pool/manager reaping to the maintenance
    interval, and surfaces the scheduler's liveness (``scheduler_busy``
    / ``current_card_id``) in the payload. No browser state is built
    here — the runtime stays lazy, built on first tool use. Returns
    the ticker (test/inspection seam).
    """
    global _browser_heartbeat
    if _browser_heartbeat is None:
        get_health_aggregator()  # ensures paths.health_bus exists
        try:
            from ralphman.browser.heartbeat import BrowserHeartbeatTicker
        except ImportError:  # running with ralphman/ itself on sys.path
            try:
                from browser.heartbeat import BrowserHeartbeatTicker
            except ImportError:
                import logging
                logging.getLogger(__name__).warning(
                    "browser heartbeat unavailable; skipping ticker wiring",
                    exc_info=True)
                return None
        # The scheduler is resolved lazily inside the tick (the module
        # level singleton may not exist yet at start time).
        _browser_heartbeat = BrowserHeartbeatTicker(
            health_bus=paths.health_bus,
            scheduler=_BrowserHeartbeatSchedulerRef())
    _browser_heartbeat.start()
    return _browser_heartbeat


def stop_browser_heartbeat(timeout: float = 2.0) -> None:
    """Stop the browser heartbeat ticker and join its thread."""
    global _browser_heartbeat
    ticker = _browser_heartbeat
    _browser_heartbeat = None
    if ticker is not None:
        ticker.stop(timeout=timeout)


class _BrowserHeartbeatSchedulerRef:
    """Late-bound scheduler for the heartbeat ticker.

    The ticker may start before (or outlive) the scheduler singleton,
    so the liveness reads resolve ``paths.scheduler`` per tick instead
    of capturing an instance. Missing (or not-yet-built) scheduler
    reports idle.
    """

    @property
    def loop_busy(self) -> bool:
        scheduler = paths.scheduler
        if scheduler is None:
            return False
        return bool(getattr(scheduler, "loop_busy", False))

    @property
    def current_card_id(self):
        scheduler = paths.scheduler
        if scheduler is None:
            return None
        return getattr(scheduler, "current_card_id", None)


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
            # The worktree root the feature worktrees are created
            # under (configurable via paths.configure(worktree_root=)).
            worktree_root=paths.WORKTREE_ROOT_DIR,
            # Backstop: the housekeeping loop also sweeps the
            # watch dispatcher's pending subscriptions, so transitions
            # that bypassed the hooks still fire.
            watch_sweep=get_watch_dispatcher().sweep,
            health_bus=paths.health_bus)
    get_scheduler()  # ensures the scheduler exists and the hooks are wired
    return paths.coordinator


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


def get_card_link_consumer() -> card_link_consumer_module.CardLinkConsumer:
    """Return the module-level CardLinkConsumer, constructing it lazily.

    The consumer is the handoff: a daemon thread inside this process
    reading board creation events off the durable log and persisting
    the chat-card link for cards created with a chat id. It is built
    against the module-level chat store (tests may replace
    ``paths.chat_store`` before the first call, or replace
    ``paths.card_link_consumer`` directly).
    """
    if paths.card_link_consumer is None:
        # The consumer publishes its per-pass health heartbeat onto
        # the health bus (built lazily alongside the aggregator).
        get_health_aggregator()
        paths.card_link_consumer = card_link_consumer_module.CardLinkConsumer(
            paths.get_chat_store(), health_bus=paths.health_bus)
    return paths.card_link_consumer


def _start_card_link_consumer() -> None:
    """Start the card-link consumer's thread (idempotent).

    Called from ``system_start`` alongside the chat consumer: the
    chat-card link is a durable queued write, so the consumer thread
    runs whenever the system runs.
    """
    get_card_link_consumer().start()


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


def get_subagent_worker():
    """Re-export: the worker lives in ``.subagent_service`` (file-size split)."""
    from .subagent_service import get_subagent_worker as _get
    return _get()



def _subagent_delivery_hook(run_id: str) -> None:
    """Re-export: the hook lives in ``.subagent_service`` (file-size split)."""
    from .subagent_service import _subagent_delivery_hook as _hook
    _hook(run_id)



def _start_subagent_worker() -> None:
    """Re-export: the worker start lives in ``.subagent_service``."""
    from .subagent_service import _start_subagent_worker as _start
    _start()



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
    # The worktree hook fires right after the ``wip`` move, before
    # the loop worker starts (the loop's workspace comes from the
    # feature's worktree; see scheduler_service.loop_runner).
    scheduler.on_card_started = getattr(
        coordinator, "on_card_started", None)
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
    of its own: every :data:`~ralphman.consumers.watchdog.WATCHDOG_INTERVAL`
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
    by the health endpoint. Every report is also forwarded onto the SSE
    ``health`` channel by the health bridge (see health/bridge.py), so
    the health screen stays live without polling. Tests may replace
    ``paths.health_aggregator`` directly.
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
        # Bridge the health bus onto the SSE ``health`` channel: every
        # report publishes a lightweight health_updated signal so the
        # health screen refetches without polling. Imported lazily: the
        # bridge is the only place the health package touches the SSE
        # bus.
        try:
            from ralphman.health import bridge as health_bridge
        except ImportError:  # running with ralphman/ itself on sys.path
            from health import bridge as health_bridge
        health_bridge.install_sse_bridge(
            paths.health_aggregator, event_bus_module.bus)
    return paths.health_aggregator


def get_log_exporter() -> log_exporter_module.LogExporter:
    """Return the module-level LogExporter, constructing it on first use.

    The exporter is a daemon thread inside this process, wired with the
    real board store and the data dir's ``.ralph`` directory
    (``paths.RUNS_DIR``, decision 10). Tests may replace
    ``paths.log_exporter`` directly.
    """
    if paths.log_exporter is None:
        # The exporter publishes its per-pass health heartbeat onto
        # the health bus (built lazily alongside the aggregator).
        get_health_aggregator()
        paths.log_exporter = log_exporter_module.LogExporter(
            paths.get_board_store(), target_root=paths.RUNS_DIR,
            health_bus=paths.health_bus)
    return paths.log_exporter
