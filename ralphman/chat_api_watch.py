"""Cancel-watch: the escape hatch while a watch is pending.

Extracted from ``chat_api.py`` to keep that module under the
file-size guardrail. ``chat_api`` re-exports the public names so the
route handlers and tests keep working.
"""

from __future__ import annotations

import json
import logging

from chat_engine.context import _dangling_watch_calls
import paths
import turns as turn_manager_module

from chat_api import _decorate_chat_state

logger = logging.getLogger("ralphman.chat-api")


def cancel_watch(chat_id: str) -> dict:
    """Cancel the chat's pending watch: the escape hatch while waiting.

    With watch parking the user is blocked while a watch is
    pending — if the watched goal never reaches its condition the chat
    is locked. This endpoint is the explicit way out:

    * the chat's pending watch subscription rows are marked
      ``cancelled`` (best-effort — the escape hatch must work even for
      orphans whose rows were lost);
    * a synthetic ``tool`` result is appended against the dangling
      watch call_id saying the watch was cancelled by the user, so the
      history stays well-formed (the one place a synthetic tool result
      is legitimate: the call exists, the condition will never be
      evaluated, the history must close);
    * the chat-level stop flag is cleared (the user has acted; the
      loop is theirs to restart).

    Raises :class:`ChatNotFoundError` for an unknown chat and
    :class:`ValueError` when no watch is pending (the route maps it to
    409).
    """
    store = paths.get_chat_store()
    store.get_chat(chat_id)  # ChatNotFoundError -> 404
    messages = store.list_messages(chat_id)
    dangling = _dangling_watch_calls(messages)
    if not dangling:
        raise ValueError("No watch is pending for this chat.")
    # Cancel the chat's pending subscription rows (best-effort: the
    # history-closing result below is the authoritative unblock).
    try:
        paths.get_board_store().cancel_pending_for_chat(chat_id)
    except Exception:  # noqa: BLE001 - the result closes the history anyway
        logger.warning("watch subscription cancel failed for chat %s",
                       chat_id, exc_info=True)
    # Close the history: one synthetic result per dangling watch call.
    for call in dangling:
        name = (call.get("function") or {}).get("name", "watch")
        store.add_message(
            chat_id, "tool",
            "Watch cancelled by the user (%s). The condition will not "
            "be evaluated; you may continue." % name,
            tool_call_id=call.get("id"))
    # The user has acted: clear the chat-level stop flag.
    turn_manager_module.manager.clear_stop(chat_id)
    # Return the decorated record (messages + watchPending/turnRunning/
    # stopFlagged) so the UI can reconcile the waiting indicator
    # immediately, exactly like GET /api/chats/<id>.
    chat = store.get_chat(chat_id)
    chat["messages"] = store.list_messages(chat_id)
    _decorate_chat_state(chat_id, chat)
    return chat


def _reject_if_watch_pending(store, chat_id: str) -> None:
    """Raise :class:`ValueError` while the chat has a dangling watch call.

    The parked-turn guard (watch parking): the last assistant message
    carries a watch tool call whose result has not arrived yet (the
    dispatcher appends it when the watch fires). The error names the
    pending watch (tool name, target id, condition) so the user knows
    what the chat is waiting for.
    """
    try:
        messages = store.list_messages(chat_id)
    except Exception:  # noqa: BLE001 - an unreadable chat is not the guard
        return
    dangling = _dangling_watch_calls(messages)
    if not dangling:
        return
    call = dangling[0]
    name = (call.get("function") or {}).get("name", "watch")
    try:
        arguments = json.loads(
            (call.get("function") or {}).get("arguments") or "{}")
    except (TypeError, ValueError):
        arguments = {}
    target = (arguments.get("goal_id") or arguments.get("feature_id")
              or "?")
    condition = arguments.get("until") or "?"
    raise ValueError(
        "This chat is waiting for a watch to complete (%s: %s '%s', "
        "condition '%s'). You cannot send messages until the watch "
        "fires or is cancelled." % (name, "goal" if "goal_id" in arguments
                                    else "feature", target, condition))
