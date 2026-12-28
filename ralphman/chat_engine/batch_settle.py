#!/usr/bin/env python3
"""The batch-settle seam: one resume per announced tool-call batch.

A single assistant message may announce several parkable tool calls
(any mix of ``goal_watch``, ``feature_watch`` and ``subagent`` — the
registry lives in :mod:`ralphman.chat_engine.park`). The agreed
delivery contract is: the chat's turn resumes EXACTLY ONCE for such a
batch, only after every announced call in that message has a tool
result — never mid-batch, which would expose the model to a
half-answered history.

Batch identity is one assistant message: the ``tool_calls`` array of a
single row in the chat's message table. That table is the single
source of truth for settlement — every delivery system appends its
result/digest against a call id and then asks
:func:`batch_settled` (or its store-bound wrapper :func:`is_settled`)
whether the originating message is now fully answered. Consumers:

* the watch dispatcher's delivery
  (:mod:`ralphman.watch_dispatcher.delivery`) after appending a
  fired subscription's result;
* the subagent parked-batch delivery
  (:mod:`ralphman.subagent.parking`) after appending digests;
* the cancel-watch endpoint (:mod:`ralphman.chat_api.watch`) after
  closing dangling calls with synthetic results.

The subscription/run tables stay the source of truth for what FIRES;
this module only answers settlement. A batch whose resolvable call id
cannot be located (a legacy delivery that appended a standalone
result) settles trivially, so the resume still happens exactly as it
did before batch settlement existed.
"""

from __future__ import annotations

import logging

from .park import _answered_call_ids

logger = logging.getLogger("ralphman.chat-engine")

#: The set of tool-call ids answered by a ``tool``-role result in a
#: history (re-exported from :mod:`ralphman.chat_engine.park` under a
#: public name — the settlement consumers key on it).
answered_ids = _answered_call_ids


def assistant_message_of(messages: list, call_id) -> dict | None:
    """The assistant message announcing ``call_id``, or ``None``.

    The batch the call belongs to: the ``tool_calls`` array of the
    single assistant row whose announcement carries the id. ``None``
    when no assistant message in the history announces it.
    """
    wanted = str(call_id)
    for message in messages:
        if message.get("role") != "assistant":
            continue
        for call in message.get("tool_calls") or []:
            if call.get("id") is not None and str(call["id"]) == wanted:
                return message
    return None


def batch_settled(messages: list, call_id,
                  ignore_ids=None) -> bool:
    """Whether the batch announcing ``call_id`` is fully answered.

    Settled = every announced call id in the originating assistant
    message has a matching ``tool``-role result in ``messages``,
    except the ids in ``ignore_ids``: calls no delivery can ever
    answer (a spawn that failed at dispatch time leaves no run
    record, so no result can arrive) are accounted for by the caller
    and must not wedge the batch forever. When the history does not
    carry the call's assistant message (a standalone delivered
    result, a legacy shape), the batch is trivially settled: the
    delivery must never wedge on an unresolvable id.
    """
    message = assistant_message_of(messages, call_id)
    if message is None:
        return True
    answered = _answered_call_ids(messages)
    ignore = {str(call_id) for call_id in (ignore_ids or ())}
    for call in message.get("tool_calls") or []:
        announced_id = call.get("id")
        if not announced_id:
            continue
        if str(announced_id) in ignore:
            continue
        if str(announced_id) not in answered:
            return False
    return True


def is_settled(store, chat_id: str, call_id,
               ignore_ids=None) -> bool:
    """Store-bound :func:`batch_settled` for one chat (best-effort).

    A failed history read answers ``False``: the delivery that asked
    keeps its result stored and the next settle pass (the drain, the
    next run-finished hook, a later cancel) re-runs the check —
    settlement is idempotent, a wedged resume is not recoverable here.
    """
    try:
        messages = store.list_messages(chat_id)
    except Exception:  # noqa: BLE001 - the next settle pass retries
        logger.debug("batch settle: could not read chat %s history",
                     chat_id, exc_info=True)
        return False
    return batch_settled(messages, call_id, ignore_ids=ignore_ids)


def resume_if_settled(resume, store, chat_id: str, call_id) -> bool:
    """Resume ``chat_id`` only when the batch announcing ``call_id``
    is fully answered. Returns whether a resume was started.

    ``resume`` is the injectable resume entry point
    ``(chat_id) -> None`` (production: ``chat_api.resume_chat_turn``).
    A resume failure is logged and swallowed: the results are stored,
    and the next settle pass (or the user) retries.
    """
    if not is_settled(store, chat_id, call_id):
        return False
    try:
        resume(chat_id)
    except Exception as exc:  # noqa: BLE001 - the next pass retries
        logger.warning("batch settle: resume of chat %s failed (%s); "
                       "the batch is settled and the results are stored",
                       chat_id, exc, exc_info=True)
        return False
    return True


def try_resume(store, chat_id: str, call_id, resume_fn=None) -> bool:
    """Resume when the batch is settled, resolving the resume entry
    point lazily (production seam; injectable for tests).

    Used by paths that have no resume seam of their own (the cancel
    endpoint). ``None`` when no chat engine exists in this process.
    """
    if resume_fn is None:
        try:
            from chat_api import resume_chat_turn
            resume_fn = resume_chat_turn
        except ImportError:
            logger.debug("batch settle: no chat engine in this process; "
                         "chat %s is not resumed", chat_id)
            return False
    return resume_if_settled(resume_fn, store, chat_id, call_id)
