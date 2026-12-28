#!/usr/bin/env python3
"""Parked-batch delivery: one tool result per subagent call, ONE resume.

The delivery side of subagent parking. A chat turn that called the
``subagent`` tool parks like a watch turn does (the call dangles in
the persisted history); the worker runs the briefs and — through the
worker's ``on_run_finished`` hook — calls :func:`deliver_if_batch_settled`
after every job. This module answers the parked calls with a bounded
digest (:mod:`ralphman.subagent.digest`) and resumes the chat ONCE per
settled assistant-message batch:

* every dangling ``subagent`` call is matched to its run by the
  stored ``tool_call_id`` (runs whose call was already answered —
  delivered in a previous batch, or answered by the cancel path —
  produce no second result);
* one ``tool``-role digest result is appended per matched call of the
  candidate batch, each published as a ``message`` event (the same
  shape the watch dispatcher publishes, so an open chat view renders
  live);
* settlement is BATCH-SCOPED (the message table is the single source
  of truth — :mod:`ralphman.chat_engine.batch_settle`): the hook's own
  run must be terminal (its call still dangles), its batch is the
  candidate, and the digest appends are followed by a settle check —
  the resume starts only when EVERY announced call in the candidate's
  assistant message has a result. A batch that also announced watch
  calls (or sibling subagent calls whose runs are still running) does
  NOT resume on subagent delivery: the watch delivery, the sibling's
  run-finished hook, or the cancel path runs the same check and starts
  the one resume. A stray run of an older, unrelated batch left
  ``running`` never delays the candidate batch's delivery or resume.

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
    from ralphman.chat_engine.batch_settle import (answered_ids,
                                                   is_settled)
    from ralphman.chat_engine.park import dangling_parkable_calls
except ImportError:  # running with ralphman/ itself on sys.path (server)
    from chat_engine.batch_settle import (answered_ids,
                                          is_settled)
    from chat_engine.park import dangling_parkable_calls

from .digest import format_digest, format_tail

logger = logging.getLogger("ralphman.subagent-delivery")

#: The tool name this delivery answers (the park registry member).
SUBAGENT_TOOL_NAME = "subagent"


def _tool_name(call: dict) -> str:
    return str((call.get("function") or {}).get("name") or "")


def _running_call_ids(runs: list) -> set:
    """The tool-call ids of every still-``running`` run of the chat."""
    return {str(run.get("tool_call_id")) for run in runs
            if run.get("status") == "running"
            and run.get("tool_call_id") is not None}


def _candidate_batches(store, chat_id: str, runs: list, hook_call_id):
    """The chat's deliverable subagent batches, oldest assistant first.

    A batch is one assistant message's ``tool_calls`` array. A
    deliverable candidate holds at least one dangling, unanswered
    ``subagent`` call whose run is not ``running`` (a run still going
    makes its own call undeliverable), and no still-``running`` run
    belongs to the message (the batch is the unit of settlement —
    delivering one member of a batch whose sibling runs are still
    going would resume the chat mid-batch). Unanswered calls with NO
    run record (a spawn that failed at dispatch time) do not block the
    batch: no delivery can ever answer them, so holding the batch
    would wedge it forever; the delivery logs the gap and the settle
    check treats them as unanswerable (they never land a result).

    ``hook_call_id`` (the hook's own run's call id, when known) is
    returned first: the run-finished hook fires for that run, so its
    batch is the natural candidate. Batches of OTHER assistant
    messages are older leftovers (a crash between append and resume,
    a run finished without the hook firing) and are delivered by the
    same idempotent pass.
    """
    try:
        messages = store.list_messages(chat_id)
    except Exception:  # noqa: BLE001 - no reads, no delivery this pass
        logger.warning("subagent delivery: could not read chat %s history",
                       chat_id, exc_info=True)
        return []
    answered = answered_ids(messages)
    running = _running_call_ids(runs)
    runs_by_call = {}
    for run in runs:
        call_id = run.get("tool_call_id")
        if call_id is not None:
            runs_by_call.setdefault(str(call_id), run)
    batches = []
    for message in messages:
        if message.get("role") != "assistant":
            continue
        calls = message.get("tool_calls") or []
        sub_ids = [str(call.get("id")) for call in calls
                   if call.get("id") is not None
                   and _tool_name(call) == SUBAGENT_TOOL_NAME]
        if not sub_ids:
            continue
        if any(call_id in running for call_id in sub_ids):
            continue  # a sibling run is still going: batch not settled
        # Deliverable when at least one unanswered subagent call of the
        # message has a run record to answer it (an unanswered call
        # with no run — a spawn that failed at dispatch time — never
        # gets a result, so it must not wedge the batch).
        deliverable = any(call_id not in answered
                          and call_id in runs_by_call
                          for call_id in sub_ids)
        if not deliverable:
            continue
        batches.append((message, calls, sub_ids, answered, runs_by_call))
    if hook_call_id is not None:
        wanted = str(hook_call_id)
        batches.sort(key=lambda batch: 0 if wanted in batch[2] else 1)
    return batches


def deliver_if_batch_settled(store, chat_id: str, emit,
                             resume_fn=None, run_id=None) -> bool:
    """Deliver the chat's settled subagent batch; return True if resumed.

    Called by the worker's ``on_run_finished`` hook after every job.
    ``run_id`` (optional) identifies the run the hook just finished:
    while THAT run is still ``running`` (a late terminal write) there
    is nothing to deliver, and its call's batch is the delivery
    candidate. Settlement is per-batch (see the module docstring): the
    digests append, then the settle check over the chat's message
    table decides — a batch that also announced watch calls, or whose
    sibling call's run is still going, stores its digests WITHOUT
    resuming; the sibling's delivery (or the cancel path) runs the same
    check. A stray run of an older, unrelated batch never delays this
    batch. A vanished chat is a quiet no-op.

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
    hook_call_id = None
    if run_id is not None:
        hook_run = next((run for run in runs
                         if str(run.get("id")) == str(run_id)), None)
        if hook_run is None:
            logger.debug("subagent delivery: hook run %s vanished "
                         "(chat %s)", run_id, chat_id)
            return False
        if hook_run.get("status") == "running":
            return False  # the run the hook fired for is not terminal
        hook_call_id = hook_run.get("tool_call_id")
    batches = _candidate_batches(store, chat_id, runs, hook_call_id)
    if not batches:
        return False
    message, calls, sub_ids, answered, runs_by_call = batches[0]
    delivered = False
    for call in calls:
        call_id = call.get("id")
        if call_id is None or _tool_name(call) != SUBAGENT_TOOL_NAME:
            continue
        call_id = str(call_id)
        if call_id in answered:
            continue  # this call's run already delivered (or cancelled)
        run = runs_by_call.get(call_id)
        if run is None:
            logger.warning("subagent delivery: no run for call %s "
                           "(chat %s); nothing to deliver", call_id, chat_id)
            continue  # spawn failed / already answered: no result for this call
        try:
            stored = _append_result(store, chat_id, call_id, run, emit)
        except Exception:  # noqa: BLE001 - log and continue the batch
            logger.error("subagent delivery: result append failed for "
                         "call %s (chat %s)", call_id, chat_id,
                         exc_info=True)
            continue
        delivered = True
        _emit_message(emit, chat_id, stored)
    if not delivered:
        return False
    # Settlement (batch-scoped): the digests append, then the shared
    # settle check decides over the WHOLE batch. A watch sibling with
    # no result yet holds the resume (the watch delivery, the cancel
    # path, or this hook's next pass answers it and runs the same
    # check). A sibling subagent call whose run is terminal but
    # undelivered also holds it. A call no delivery can ever answer
    # (a spawn that failed at dispatch time — no run record, no
    # result; logged above) is passed as ignored: it must never wedge
    # the batch (the pre-batch semantics).
    unanswerable = [call_id for call_id in sub_ids
                    if runs_by_call.get(call_id) is None]
    if not is_settled(store, chat_id, sub_ids[0],
                      ignore_ids=unanswerable):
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
