"""Service lifecycle: start/stop/status control for the in-server threads.

Extracted from the ``scheduler_service`` module (file-size split): the
scheduler start/stop helpers, the coordinator control, and the
system-level start/stop/status actions the UI's single
"Start work / Stop work" button calls.
"""

from __future__ import annotations

import paths

from .services import (
    _start_chat_consumer,
    _start_pipeline_consumer,
    _start_watch_dispatcher,
    get_coordinator,
    get_scheduler,
)
from .status import coordinator_status_payload, scheduler_status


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
