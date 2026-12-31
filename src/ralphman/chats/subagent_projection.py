"""Read-time projection: subagent transcript rows -> event-view rows.

The ``messages`` table is the single record of a run's transcript —
there is no events mirror. Views that want the canonical event stream
the shared JS renderer (:mod:`ralphman.events.log_events` wire model)
consumes project the rows at read time. This module owns that
projection so every surface — the subagent-events HTTP endpoint and
the live append publish on the chat's channel — speaks one dialect
and the client renderer is reused unchanged.

Projection rules (role-driven, page-independent):

* ``assistant`` -> ``model_message``: the content plus the embedded
  tool calls (flattened to ``{name, arguments}`` — the renderer
  renders a call exactly once, from here) and the message's usage.
* ``tool`` -> ``tool_result``: the result text (``payload.result``).
* ``user``/``system`` -> ``user_message``/``system_prompt``: kinds the
  renderer shows nothing for inline (the seeded task brief is
  surfaced by the dialog's run header block instead).

``iteration`` is the run's model-call index: every assistant row
advances it, so a row's iteration depends on every assistant row
before it — the caller supplies the seq spine
(:meth:`chats.store.ChatStore.list_subagent_model_seqs`) so the
numbering stays identical across pages of a paged read.
"""

from __future__ import annotations

import json
import logging

logger = logging.getLogger("ralphman.chats.subagent-projection")

#: The chat-channel event type carrying one projected run event.
#: Published at append time on the parent chat's own channel (the
#: subagents dialog patches in place; a reconnect refetches).
SUBAGENT_MESSAGE_EVENT = "subagent_message"

#: The chat-channel event type carrying one terminal run-status
#: transition. Published from ``ChatStore.finish_subagent_run`` (the
#: single terminal funnel every finish path passes through) after the
#: catalogue commit — push hint only, never a durable row; clients
#: reconcile by refetching the run record.
SUBAGENT_RUN_STATUS_EVENT = "subagent_run_status"

#: Role -> event kind for the roles with no richer shaping below.
_NOTE_KINDS = {"user": "user_message", "system": "system_prompt"}


def _flat_tool_call(call: dict) -> dict:
    """Local normalization of one tool call to ``{name, arguments}``.

    The canonical flattener lives in :mod:`ralphman.events.log_events`, which
    is not importable from every layout that ships this package (the
    ``chats`` package must stay cold-importable on its own), so the
    projection carries its own copy: name from either dialect, and
    ``arguments`` serialized to a JSON string.
    """
    function = call.get("function") or {}
    name = call.get("name") or function.get("name") or ""
    arguments = call.get("arguments")
    if arguments is None:
        arguments = function.get("arguments", "{}")
    if not isinstance(arguments, str):
        arguments = json.dumps(arguments)
    return {"name": name, "arguments": arguments}


def _model_message_payload(message: dict) -> dict:
    """Flat payload for an assistant row: content, calls, usage."""
    payload: dict = {"content": message.get("content") or ""}
    calls = message.get("tool_calls")
    if calls:
        payload["tool_calls"] = [_flat_tool_call(c) for c in calls
                                 if isinstance(c, dict)]
    usage = message.get("usage")
    if isinstance(usage, dict) and usage:
        payload["usage"] = usage
    return payload


def project_subagent_message(message: dict, *, run_id: str,
                             iteration: int) -> dict:
    """Project one transcript row into the canonical event row.

    The output carries exactly the canonical wire-model keys
    (``seq``, ``run_id``, ``iteration``, ``kind``, ``step``,
    ``payload``, ``created``); ``step`` is always ``None`` (the
    subagent loop has no per-step events) and ``run_id`` is the
    run the row belongs to (the message row itself does not carry
    it — the caller knows).
    """
    role = message.get("role")
    content = message.get("content") or ""
    if role == "assistant":
        kind = "model_message"
        payload = _model_message_payload(message)
    elif role == "tool":
        kind = "tool_result"
        payload = {"result": content}
    else:
        kind = _NOTE_KINDS.get(role, role or "note")
        payload = {"content": content}
    return {
        "seq": message.get("seq"),
        "run_id": run_id,
        "iteration": iteration,
        "kind": kind,
        "step": None,
        "payload": payload,
        "created": message.get("created"),
    }


def publish_subagent_message(store, chat_id: str, run_id: str,
                             message: dict) -> None:
    """Best-effort live push of one freshly appended transcript row.

    The store is the single publisher (the same shape as the board
    store's ``card_created``): the row is committed by the caller
    before this runs, so the event is a push hint only — clients
    reconcile from the messages table on open or refetch, and a failed
    publish is logged at debug and never breaks the append.

    The iteration numbering uses the run's assistant-seq spine (the
    whole run, read here rather than carried by the caller) so the
    pushed row's ``iteration`` is identical to the read-time
    projection's.
    """
    try:
        with store._connect_chat(chat_id) as conn:
            with store._chat_read_lock(chat_id):
                store._chat_busy[chat_id] = store._chat_busy.get(
                    chat_id, 0) + 1
                try:
                    with conn:
                        spine = [row["seq"] for row in conn.execute(
                            "SELECT seq FROM messages "
                            "WHERE subagent_run_id = ? "
                            "AND role = 'assistant' ORDER BY seq ASC",
                            (run_id,))]
                finally:
                    store._chat_busy[chat_id] -= 1
        projected = project_subagent_message(
            message, run_id=run_id,
            iteration=_iteration_for(message.get("seq"), spine))
        try:
            try:
                import events as event_bus_module
            except ImportError:  # running with ralphman/ on sys.path
                from ralphman import events as event_bus_module
        except ImportError:
            # Publishing is best-effort: log, do not break the append.
            logger.debug("subagent publish: event bus unavailable",
                         exc_info=True)
            return
        event_bus_module.bus.publish(chat_id, SUBAGENT_MESSAGE_EVENT, {
            "chatId": chat_id,
            "runId": run_id,
            "event": projected,
        })
    except Exception:  # noqa: BLE001 - publishing is best-effort
        logger.debug("subagent_message publish failed", exc_info=True)


def publish_subagent_run_status(store, chat_id: str, run_id: str,
                                status: str) -> None:
    """Best-effort live push of one terminal run-status transition.

    Called by :meth:`chats.store.ChatStore.finish_subagent_run` after
    the catalogue commit (the row is the single record; this is a push
    hint only — clients reconcile by refetching). A failed publish is
    logged at debug and never breaks the finish.
    """
    try:
        try:
            import events as event_bus_module
        except ImportError:  # running with ralphman/ on sys.path
            from ralphman import events as event_bus_module
    except ImportError:
        # Publishing is best-effort: log, do not break the finish.
        logger.debug("subagent status publish: event bus unavailable",
                     exc_info=True)
        return
    try:
        event_bus_module.bus.publish(chat_id, SUBAGENT_RUN_STATUS_EVENT, {
            "chatId": chat_id,
            "runId": run_id,
            "status": status,
        })
    except Exception:  # noqa: BLE001 - publishing is best-effort
        logger.debug("subagent_run_status publish failed", exc_info=True)


def _iteration_for(seq, model_seqs: list[int]) -> int:
    """Model-call index for a row at ``seq``: assistant rows at or
    before it. Page-independent (the spine covers the whole run)."""
    count = 0
    for model_seq in model_seqs:
        if model_seq <= seq:
            count += 1
        else:
            break
    return count


def project_subagent_messages(messages: list[dict], *, run_id: str,
                              model_seqs: list[int]) -> list[dict]:
    """Project a transcript page into canonical event rows.

    ``model_seqs`` is the run's full assistant-seq spine (oldest
    first), so the iteration numbering does not depend on which page
    the rows came from.
    """
    return [project_subagent_message(message, run_id=run_id,
                                     iteration=_iteration_for(
                                         message.get("seq"), model_seqs))
            for message in messages]
