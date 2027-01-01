"""Service lifecycle: start/stop/status control for the in-server threads.

Extracted from the ``scheduler_service`` module (file-size split): the
scheduler start/stop helpers, the coordinator control, and the
system-level start/stop/status actions the UI's single
"Start work / Stop work" button calls.
"""

from __future__ import annotations

import ralphman.paths as paths

from .services import (
    _start_card_link_consumer,
    _start_chat_consumer,
    _start_subagent_worker,
    _start_watch_dispatcher,
    get_coordinator,
    get_scheduler,
)
from .status import coordinator_status_payload, scheduler_status


def scheduler_start() -> tuple[bool, str]:
    """Start the scheduler thread. Returns (ok, message)."""
    import ralphman.board_api as board_api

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
    import ralphman.board_api as board_api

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


def scheduler_force_progress_current() -> tuple[bool, str]:
    """Ask the currently running loop for a forced progress report.

    The loop ends its work phase at the next step boundary and runs the
    dedicated end-of-iteration progress phase; in-flight tool
    subprocesses are not killed.
    """
    sched = paths.scheduler
    if sched is None or not sched.is_running:
        return False, "Scheduler is not running."
    if not sched.force_progress_current():
        return False, "No loop is running."
    return True, "Forced progress requested."


# -- feature coordinator control -----------------------------------
#
# The coordinator is wired like the scheduler (a daemon thread in this
# process, lazily built, stopped by configure()/shutdown_all). The
# system-level start/stop below is what the UI's single "Start work /
# Stop work" button calls; the individual coordinator endpoints remain
# for finer control but are not surfaced as separate UI switches.


def coordinator_start() -> tuple[bool, str]:
    """Start the coordinator thread. Returns (ok, message).

    The coordinator resumes watching feature state: rollup detection
    and the attention-flag refresh. Startup recovery of features
    stranded in retired statuses runs first (the same contract as the
    scheduler's recovery).
    """
    import ralphman.board_api as board_api

    coord = get_coordinator()
    if coord.is_running:
        return False, "Coordinator is already running."
    coord.recover()
    coord.start()
    board_api._publish_board("coordinator_status", coordinator_status_payload())
    return True, "Coordinator started."


def coordinator_stop() -> tuple[bool, str]:
    """Stop the coordinator thread. (ok, message).

    Goal loops keep running: the scheduler is independent. A stopped
    coordinator does no rollup detection.
    """
    import ralphman.board_api as board_api

    coord = paths.coordinator
    if coord is None or not coord.is_running:
        return False, "Coordinator is not running."
    coord.stop()
    board_api._publish_board("coordinator_status", {"running": False})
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
    # The watch dispatcher's consumer thread runs whenever the
    # system runs (the hook path is the primary firing mechanism).
    _start_watch_dispatcher()
    # The chat consumer's thread runs whenever the system runs
    # — chat classification is a durable queued job with retry.
    _start_chat_consumer()
    # The card-link consumer's thread runs whenever the system runs
    # — the chat-card link is a durable queued write with retry.
    _start_card_link_consumer()
    # The subagent worker's thread runs whenever the system runs —
    # a queued subagent brief is durable work with the parked-batch
    # delivery hook firing after every job.
    _start_subagent_worker()
    import ralphman.board_api as board_api
    board_api._publish_board("scheduler_status", scheduler_status())
    return True, " ".join(messages)


def system_stop() -> tuple[bool, str]:
    """Stop the goal scheduler and the coordinator together.

    The UI's single "Stop work" action. Stopping the scheduler cancels
    any running loop; stopping the coordinator stops rollup detection.
    Both are safe when already stopped.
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
    # The chat consumer thread is stopped with the system (an
    # in-flight classification finishes first — the thread checks the
    # stop event between events).
    chat_consumer = paths.chat_consumer
    if chat_consumer is not None and chat_consumer.is_running:
        chat_consumer.stop()
        messages.append("Chat consumer stopped.")
    card_link_consumer = paths.card_link_consumer
    if card_link_consumer is not None and card_link_consumer.is_running:
        card_link_consumer.stop()
        messages.append("Card-link consumer stopped.")
    # The subagent worker is stopped with the system: stopping it
    # ends its in-flight brief (the worker cancels the run on stop).
    subagent_worker = paths.subagent_worker
    if subagent_worker is not None and subagent_worker.is_running:
        subagent_worker.stop()
        messages.append("Subagent worker stopped.")
    # The dispatcher's sweep backstop lives in the
    # coordinator's housekeeping loop, so stopping the coordinator
    # stops the sweep too; the consumer thread is left running (it is
    # cheap and idempotent — the sweep is the backstop, not the path).
    import ralphman.board_api as board_api
    board_api._publish_board("scheduler_status", scheduler_status())
    return True, " ".join(messages)


def system_status() -> dict:
    """Combined scheduler + coordinator status for the system endpoints."""
    return {
        "scheduler": scheduler_status(),
        "coordinator": coordinator_status_payload(),
    }
