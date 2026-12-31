"""Lazily built subagent worker service and its parked-batch delivery hook.

Extracted from ``services.py`` (file-size split): the module-level
SubagentWorker singleton, its start helper, and the post-job hook that
resumes a chat once the last run of a parked batch ends.
"""

from __future__ import annotations

import paths

try:
    from ralphman.scheduler_service import services as _services
    from ralphman.subagent import worker as subagent_worker_module
    from ralphman.subagent.cancellation import cancellation
    from ralphman.subagent.parking import deliver_if_batch_settled
except ImportError:  # running with ralphman/ itself on sys.path (server)
    # ``paths`` above already forced the package root onto ``sys.path``
    # when the parent package was imported, so the package-qualified
    # import of the services module resolves under both styles.
    from scheduler_service import services as _services
    import subagent.worker as subagent_worker_module
    import subagent.cancellation as _subagent_cancellation_module
    import subagent.parking as _subagent_parking_module
    cancellation = _subagent_cancellation_module.cancellation
    deliver_if_batch_settled = _subagent_parking_module.deliver_if_batch_settled


def get_subagent_worker() -> subagent_worker_module.SubagentWorker:
    """Return the module-level SubagentWorker, constructing it lazily.

    The worker is the consumer side of the subagent handoff: a daemon
    thread inside this process reading ``subagent.job`` rows off the
    durable queue and running the briefs sequentially. It is wired with
    the production per-run cancellation registry (the chat-stop path
    cancels through the same registry) and the parked-batch delivery
    hook (``subagent.parking.deliver_if_batch_settled``): every finished
    job hands the run id to the hook, which resumes the chat ONCE the
    last run of a parked batch ends. Tests may replace
    ``paths.subagent_worker`` directly.
    """
    if paths.subagent_worker is None:
        # The worker publishes its per-pass health heartbeat onto the
        # health bus (built lazily alongside the aggregator). The
        # store is constructed here, from ``paths`` as configured
        # when this getter first runs — every caller (the server's
        # boot path, ``system_start``) runs well after
        # ``paths.configure``, and the store is the SAME one the chat
        # engine's spawn branch writes through (``paths.get_chat_store``
        # is the configured module's accessor, never an unconfigured
        # twin import).
        _services.get_health_aggregator()
        paths.subagent_worker = subagent_worker_module.SubagentWorker(
            paths.get_chat_store(), health_bus=paths.health_bus,
            cancel_event_factory=cancellation,
            on_run_finished=_subagent_delivery_hook)
    return paths.subagent_worker


def _subagent_delivery_hook(run_id: str) -> None:
    """The worker's post-job hook: deliver a settled parked batch.

    Resolves the run's chat through the current chat store and hands it
    to :func:`deliver_if_batch_settled` with the SSE publish seam and
    the engine's resume entry point. A vanished run/chat is a quiet
    no-op (the hook runs for every job of every chat); publish and
    resume failures are logged inside the delivery module.
    """
    try:
        run = paths.get_chat_store().get_subagent_run(run_id)
    except Exception:  # noqa: BLE001 - the hook must never fail a job
        import logging
        logging.getLogger(__name__).debug(
            "subagent delivery: run %s lookup failed", run_id,
            exc_info=True)
        return
    try:
        from chat_api import turns as chat_api_turns
        resume_fn = chat_api_turns.resume_chat_turn
    except ImportError:  # pragma: no cover - engine import fallback
        resume_fn = None
    deliver_if_batch_settled(
        paths.get_chat_store(), run["chat_id"],
        _services.event_bus_module.bus.publish, resume_fn=resume_fn,
        run_id=run["id"])


def _start_subagent_worker() -> None:
    """Start the subagent worker's consumer thread (idempotent).

    Called from ``system_start`` alongside the chat consumer and from
    the server's boot path (``server._start_subsystems``): a queued
    brief is durable work, so the worker thread runs from server boot
    — independent of "Start work" — so a parked chat's delivery can
    always fire and the health heartbeat always publishes.
    """
    get_subagent_worker().start()
