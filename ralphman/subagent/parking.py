#!/usr/bin/env python3
"""Parked-batch delivery: one tool result per subagent call, ONE resume.

The delivery side of subagent parking. A chat turn that called the
``subagent`` tool parks like a watch turn does (the call dangles in
the persisted history); the worker runs the briefs and — through the
worker's ``on_run_finished`` hook — calls :func:`deliver_if_batch_settled`
after every job. This module answers the parked calls with a bounded
digest (:mod:`ralphman.subagent.digest`) and resumes the chat ONCE,
when the LAST run of the parked batch is no longer ``running``:

* every dangling ``subagent`` call is matched to its run by the
  stored ``tool_call_id`` (runs whose call was already answered —
  delivered in a previous batch, or answered by the cancel path —
  produce no second result);
* one ``tool``-role digest result is appended per matched call, each
  published as a ``message`` event (the same shape the watch
  dispatcher publishes, so an open chat view renders live);
* a single ``subagent_resumed`` event fires, then exactly ONE resume
  turn starts — the batch resumes once, never once per run.

Ordering contract (same as the watch delivery): the results are
appended BEFORE the resume starts, because the resume turn runs from
the persisted history. Queued user messages drain through the resume
turn's normal machinery after the results.

A crash between appending results and the resume leaves the chat
parked with answered calls: the next job of ANY chat hands the hook
here again (the check is idempotent), so a later run finishing
delivers the resume. A crash mid-append (results split across two
batches) resumes the chat with the delivered digests; the undelivered
call's result is dropped — a logged gap, accepted (the watch
dispatcher's replay covers watches only).
"""

from __future__ import annotations

import logging

from ralphman.chats import ChatNotFoundError

try:
    from ralphman.chat_engine.park import (dangling_parkable_calls,
                                           _answered_call_ids)
except ImportError:  # running with ralphman/ itself on sys.path (server)
    from chat_engine.park import (dangling_parkable_calls,
                                  _answered_call_ids)

from .digest import format_digest, format_tail

logger = logging.getLogger("ralphman.subagent-delivery")

#: The tool name this delivery answers (the park registry member).
SUBAGENT_TOOL_NAME = "subagent"


def _tool_name(call: dict) -> str:
    return str((call.get("function") or {}).get("name") or "")


def _subagent_dangling_calls(store, chat_id: str) -> list:
    """The chat's dangling ``subagent`` calls (``[]`` on read failure)."""
    try:
        messages = store.list_messages(chat_id)
    except Exception:  # noqa: BLE001 - no reads, no delivery this pass
        logger.warning("subagent delivery: could not read chat %s history",
                       chat_id, exc_info=True)
        return []
    return [call for call in dangling_parkable_calls(messages)
            if _tool_name(call) == SUBAGENT_TOOL_NAME]


def deliver_if_batch_settled(store, chat_id: str, emit,
                             resume_fn=None) -> bool:
    """Deliver the chat's settled subagent batch; return True if resumed.

    Called by the worker's ``on_run_finished`` hook after every job.
    When the chat still has runs ``running`` the batch is not settled
    and this is a no-op (the last run finishing triggers the real
    delivery). A vanished chat is a quiet no-op.

    ``emit`` is ``(chat_id, event, payload)``; ``resume_fn`` defaults
    to :func:`chat_api.resume_chat_turn` (injectable for tests). A
    busy chat (a turn slipped in) is logged and left for the next
    hook pass — the results are already stored, so nothing is lost,
    only the automatic resume waits.
    """
    try:
        runs = store.list_subagent_runs(chat_id)
    except ChatNotFoundError:
        logger.debug("subagent delivery: chat %s vanished; no delivery",
                     chat_id)
        return False
    except Exception:  # noqa: BLE001 - the next job's hook retries
        logger.warning("subagent delivery: run scan failed for chat %s",
                       chat_id, exc_info=True)
        return False
    if any(run.get("status") == "running" for run in runs):
        return False
    dangling = _subagent_dangling_calls(store, chat_id)
    if not dangling:
        return False
    answered = _answered_call_ids(store.list_messages(chat_id))
    delivered = False
    for call in dangling:
        call_id = str(call.get("id"))
        run = next((r for r in runs
                    if str(r.get("tool_call_id") or "") == call_id), None)
        if run is None:
            logger.warning("subagent delivery: no run for call %s "
                           "(chat %s); nothing to deliver", call_id, chat_id)
            continue  # spawn failed / already answered: no result for this call
        if call_id in answered:
            logger.warning("subagent delivery: call %s (chat %s) was "
                           "answered by a previous delivery; skipping",
                           call_id, chat_id)
            continue  # this call's run already delivered (or cancelled)
        try:
            message = _append_result(store, chat_id, call_id, run, emit)
        except Exception:  # noqa: BLE001 - log and continue the batch
            logger.error("subagent delivery: result append failed for "
                         "call %s (chat %s)", call_id, chat_id,
                         exc_info=True)
            continue
        delivered = True
        _emit_message(emit, chat_id, message)
    if not delivered:
        return False
    _emit(emit, chat_id, "subagent_resumed", {"chatId": chat_id})
    _resume(chat_id, resume_fn)
    return True


def _append_result(store, chat_id: str, call_id: str,
                   run: dict | None, emit) -> dict:
    """Append one digest tool result against ``call_id``; return the row.

    Raises on store failure (the caller logs and moves on to the next
    call). A missing run record degrades to a minimal digest — the
    call still deserves its answer.
    """
    if run is None:
        run = {"id": "(unknown)", "status": "unknown", "label": None,
               "iterations": 0}
    tail = format_tail(store, run["id"])
    result = format_digest(run, tail)
    return store.add_message(chat_id, "tool", result, tool_call_id=call_id)


def _emit(emit, chat_id: str, event: str, payload: dict) -> None:
    """Best-effort event publish (the refetch is the fallback)."""
    try:
        emit(chat_id, event, payload)
    except Exception:  # noqa: BLE001 - the banner is a hint
        logger.debug("subagent delivery: %s publish failed for chat %s",
                     event, chat_id, exc_info=True)


def _emit_message(emit, chat_id: str, message: dict) -> None:
    """Publish the stored message as a ``message`` event (watch shape)."""
    _emit(emit, chat_id, "message", dict(message, chatId=chat_id))


def _resume(chat_id: str, resume_fn) -> None:
    """Start the ONE resume turn (injectable seam).

    ``TurnBusyError`` (a turn slipped in between the append and the
    start) is logged and swallowed: the results are stored and the
    resume happens through the user's next interaction or the next
    hook pass — a busy chat must never wedge the batch.
    """
    if resume_fn is None:
        try:
            import chat_api
            resume_fn = chat_api.resume_chat_turn
        except ImportError:
            logger.warning("subagent delivery: no chat engine in this "
                           "process; chat %s stays parked", chat_id)
            return
    try:
        resume_fn(chat_id)
    except Exception as exc:  # noqa: BLE001 - TurnBusyError et al
        logger.warning("subagent delivery: resume of chat %s failed (%s); "
                       "results are stored", chat_id, exc, exc_info=True)
