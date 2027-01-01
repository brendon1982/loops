"""Cancel-watch: the escape hatch while a watch is pending.

Extracted from the package facade (``chat_api/__init__``) to keep
file-size guardrail. ``chat_api`` re-exports the public names so the
route handlers and tests keep working.
"""

from __future__ import annotations

import logging

from ralphman.chat_engine.park import SUBAGENT_TOOL_NAME, dangling_parkable_calls
import ralphman.paths as paths
from ralphman.chat_support import turns as turn_manager_module

logger = logging.getLogger("ralphman.chat-api")

#: The cancel path's resume seam (injectable for tests): resolved
#: lazily to the engine's resume entry point on first use.
_resume_fn = None


def cancel_watch(chat_id: str) -> dict:
    """Cancel the chat's pending wait: the escape hatch while parked.

    A parked chat's queued messages wait while a watch subscription or
    a subagent batch is pending — if the watched goal never reaches its
    condition, or a run wedges, the chat stays parked. This endpoint is
    the explicit way out, per dangling parkable call:

    * a subagent call: the run(s) linked by ``tool_call_id`` are
      signalled through the worker's cancellation registry (the runner
      observes the event at loop and tool boundaries and kills
      in-flight ``run_command`` subprocess trees); every still-running
      run is transitioned to ``cancelled`` here so the durable record
      is authoritative even when no worker is watching (the worker's
      status re-check makes a late arrival a no-op), and the synthetic
      result says the subagent was terminated by the user;
    * a watch call: the chat's pending watch subscription rows are
      marked ``cancelled`` (best-effort — the escape hatch must work
      even for orphans whose rows were lost), and the synthetic result
      says the watch was cancelled by the user;
    * either way: a synthetic ``tool`` result is appended against the
      dangling call_id (the one place a synthetic tool result is
      legitimate: the call exists, the wait is over, the history must
      close), and the chat-level stop flag is cleared (the user has
      acted; the loop is theirs to restart).

    Closing every dangling call also feeds the batch settle check
    (:mod:`ralphman.chat_engine.batch_settle`): when a cancelled call
    was the last unanswered member of its assistant-message batch,
    the cancel resumes the chat once — the same batch-scoped resume
    the delivery systems perform. A busy chat (a turn slipped in) is
    logged and left to the user's next interaction; the history is
    closed either way.

    Raises :class:`ChatNotFoundError` for an unknown chat and
    :class:`ValueError` when nothing is pending (the route maps it to
    409).
    """
    # Lazy: the facade re-exports this module's public names at the
    # bottom of ``chat_api/__init__``, so a module-level import of the
    # package would be circular.
    from ralphman.chat_api import _decorate_chat_state

    store = paths.get_chat_store()
    store.get_chat(chat_id)  # ChatNotFoundError -> 404
    messages = store.list_messages(chat_id)
    # Parkable-call seam: every dangling parkable call is closed below
    # regardless of family — the registry is the single predicate.
    dangling = dangling_parkable_calls(messages)
    if not dangling:
        raise ValueError("No watch is pending for this chat.")
    _cancel_subagent_runs(store, chat_id, dangling)
    # Cancel the chat's pending subscription rows (best-effort: the
    # history-closing result below is the authoritative unblock).
    try:
        paths.get_board_store().cancel_pending_for_chat(chat_id)
    except Exception:  # noqa: BLE001 - the result closes the history anyway
        logger.warning("watch subscription cancel failed for chat %s",
                       chat_id, exc_info=True)
    # Close the history: one synthetic result per dangling call.
    for call in dangling:
        name = (call.get("function") or {}).get("name", "watch")
        store.add_message(chat_id, "tool", _cancel_result_text(name),
                          tool_call_id=call.get("id"))
    # The user has acted: clear the chat-level stop flag.
    turn_manager_module.manager.clear_stop(chat_id)
    # The synthetic closes feed the batch settle check: a closed call
    # that was the last unanswered member of its batch resumes the
    # chat once (best-effort; the history is closed either way).
    _resume_settled_batch(store, chat_id, dangling)
    # Return the decorated record (messages + watchPending/turnRunning/
    # stopFlagged) so the UI can reconcile the waiting indicator
    # immediately, exactly like GET /api/chats/<id>.
    chat = store.get_chat(chat_id)
    chat["messages"] = store.list_messages(chat_id)
    _decorate_chat_state(chat_id, chat)
    return chat


def _resume_settled_batch(store, chat_id: str, dangling: list) -> None:
    """Resume the chat once when the cancelled batch settles.

    The cancel closes EVERY dangling call with a synthetic result, so
    every batch that held one is now fully answered: the shared settle
    check over the message table confirms it and the resume entry
    point starts the (single) resume turn. One attempt is enough —
    every affected batch settles by construction. A resume failure
    (a busy chat) is logged inside the settle helper and left to the
    user's next interaction — the history is closed either way.
    """
    from ralphman.chat_engine import batch_settle

    global _resume_fn
    if _resume_fn is None:
        try:
            from ralphman.chat_api import resume_chat_turn
            _resume_fn = resume_chat_turn
        except ImportError:
            logger.debug("cancel-watch: no chat engine in this process; "
                         "chat %s is not resumed", chat_id)
            return
    for call in dangling:
        call_id = call.get("id")
        if call_id is None:
            continue
        if batch_settle.resume_if_settled(_resume_fn, store, chat_id,
                                          call_id):
            return  # one resume per cancel; the settle check confirmed it


def _cancel_result_text(name: str) -> str:
    """The synthetic result for one dangling call, per family."""
    if name == SUBAGENT_TOOL_NAME:
        return "Subagent terminated by the user. You may continue."
    return ("Watch cancelled by the user (%s). The condition will not "
            "be evaluated; you may continue." % name)


def _cancel_subagent_runs(store, chat_id: str, dangling: list) -> None:
    """Signal and terminalize the subagent runs behind dangling calls.

    Each dangling ``subagent`` call is matched to its run by the stored
    ``tool_call_id``. A still-``running`` run gets the user-initiated
    termination: the per-run cancel event through the production
    registry (what the worker hands to the runner — a set event kills
    the in-flight subprocess trees at the next boundary) plus the
    terminal ``cancelled`` status here, so a chat cancelled between
    worker polls is authoritative even with no worker process. An
    already-terminal run needs no signal (its result arrives through
    the normal delivery); a vanished run record just gets its synthetic
    result below.
    """
    subagent_call_ids = {
        str(call.get("id")) for call in dangling
        if ((call.get("function") or {}).get("name")) == SUBAGENT_TOOL_NAME}
    if not subagent_call_ids:
        return
    try:
        runs = store.list_subagent_runs(chat_id)
    except Exception:  # noqa: BLE001 - the results close the history anyway
        logger.warning("subagent cancel: run scan failed for chat %s",
                       chat_id, exc_info=True)
        return
    for run in runs:
        if str(run.get("tool_call_id") or "") not in subagent_call_ids:
            continue
        try:
            if run.get("status") == "running":
                _signal_run_cancel(run["id"])
                store.finish_subagent_run(run["id"], "cancelled",
                                          error="cancelled by the user")
        except KeyError:
            logger.debug("subagent cancel: run %s vanished (chat %s)",
                         run.get("id"), chat_id)
        except Exception:  # noqa: BLE001 - never wedge the escape hatch
            logger.warning("subagent cancel failed for run %s (chat %s)",
                           run.get("id"), chat_id, exc_info=True)


def _signal_run_cancel(run_id: str) -> None:
    """Set the run's cancel event through the production registry.

    Imported lazily: the chat-stop path must work in processes that
    carry no subagent worker, and the registry module is cheap but
    must not become a hard import edge of the API surface.
    """
    try:
        from ralphman.subagent.cancellation import cancellation
    except ImportError:
        from ralphman.subagent.cancellation import cancellation
    cancellation.cancel(run_id)

