"""Process-level shutdown helpers.

Section extracted from ``server.py``: the process-level shutdown
helpers. Path constants are read through ``paths`` (attribute access,
so ``configure()`` is always honoured).
"""

from __future__ import annotations

import threading

import paths
import turns as turn_manager_module
from shared.clock import get_clock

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


def shutdown_all() -> None:
    """Stop in-server workers. Used when RalphMan exits.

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
    # The drain deadline runs on the clock seam (``shared.clock``) so
    # tests can inject a virtual clock; the timing behaviour is
    # byte-identical to direct ``time`` calls under ``RealClock``.
    clock = get_clock()
    drain_deadline = clock.monotonic() + CONSUMER_DRAIN_TIMEOUT
    if paths.coordinator is not None:
        paths.coordinator.stop(timeout=CONSUMER_DRAIN_TIMEOUT)
    if paths.pipeline_consumer is not None:
        paths.pipeline_consumer.stop(
            timeout=max(0.0, drain_deadline - clock.monotonic()))
    if paths.watch_dispatcher is not None:
        paths.watch_dispatcher.stop(
            timeout=max(0.0, drain_deadline - clock.monotonic()))
    if paths.chat_consumer is not None:
        paths.chat_consumer.stop(
            timeout=max(0.0, drain_deadline - clock.monotonic()))
    if paths.log_exporter is not None:
        paths.log_exporter.stop()
    board_api._stop_card_poller()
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
