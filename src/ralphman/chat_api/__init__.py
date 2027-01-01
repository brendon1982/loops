"""Chat helpers.

Section extracted from ``server.py``: chat store
access, message send/stop, and chat listing. Path/store access goes
through ``paths``; turns run on the shared turn manager.
"""

from __future__ import annotations

import json
import logging
import sys
from urllib.parse import unquote

from ralphman.chat_support import chat_classifier
import ralphman.chat_engine as chat_engine
from ralphman.chat_engine.compaction_flags import compacted_dropped_view
from ralphman.chat_engine.context import resolve_compact_mode
from ralphman.chat_engine.park import dangling_parkable_calls
import ralphman.ask_agent_templates as ask_agent_templates
import ralphman.chats as chats
from ralphman.chats import ChatNotFoundError, QueueFullError
import ralphman.events as event_bus_module
import ralphman.paths as paths
from ralphman.shared.token_usage import call_usage
from ralphman.chat_support import turns as turn_manager_module

# Re-exported so tests (and the handler) can catch a busy chat.
TurnBusyError = turn_manager_module.TurnBusyError

# Re-exported so the route handler can map a full queue to its status.
QueueFullError = QueueFullError

# Turn entry points (send/resume/stop) and the cancel-watch escape
# hatch live in sibling modules (extracted to keep this file under the
# file-size guardrail). The siblings import the shared helpers
# (``_detect_chat_shell``, ``get_settings``, ``_decorate_chat_state``)
# from this module, so the re-export
# happens at the bottom of the file — after those helpers are defined
# — to avoid a circular-import problem. The re-exported names keep
# ``chat_api.send_chat_message`` and friends working for the route
# handlers, the dispatcher and the tests.

logger = logging.getLogger("ralphman.chat-api")


def list_chats() -> list[dict]:
    """Return the chat catalogue, oldest first.

    Each record also carries ``queuedCount``: how many messages the
    chat has waiting in its queue (0 when empty). The side list badges
    chats with pending messages so they are visible even when the chat
    is not open; the queued text itself stays out of the list payload.
    """
    store = paths.get_chat_store()
    chats_list = store.list_chats()
    for chat in chats_list:
        chat["queuedCount"] = store.queued_count(chat["id"])
    return chats_list


def create_chat(title: str = None) -> dict:
    """Create a chat and publish ``chat_created`` on the global channel.

    The record ({chatId, title, position}) rides the global ``chats``
    bus channel so every tab's catalogue can insert the row in place —
    no per-chat publish: the new chat has no open stream to update.
    Publishing is best-effort (see :func:`_publish_catalogue_event`).
    """
    chat = paths.get_chat_store().create_chat(title)
    _publish_catalogue_event("chat_created", {
        "chatId": chat["id"],
        "title": chat["title"],
        "position": chat["position"],
    })
    return chat


def _publish_catalogue_event(event_type: str, payload: dict) -> None:
    """Best-effort publish of one chat-catalogue event on ``chats``.

    A failed publish must never break the mutation that produced the
    event: the store write is already committed, and the bus can drop
    slow subscribers anyway (the client reconciles on its next fetch).
    """
    try:
        event_bus_module.bus.publish(CHATS_CHANNEL, event_type, payload)
    except Exception:  # noqa: BLE001 - a catalogue event is a hint
        logger.debug("failed to publish %s on the %r channel",
                     event_type, CHATS_CHANNEL, exc_info=True)


def _publish_queue_event(event_type: str, payload: dict) -> None:
    """Best-effort publish of one queue event on the chat's own channel.

    The queue strip is push-driven: ``queued``, ``queue_removed`` and
    ``queue_drained`` ride the chat's own channel (the same channel the
    ``message`` / ``turn_*`` events use) so the open strip patches in
    place without a per-event refetch. Publishing is best-effort, same
    discipline as :func:`_publish_catalogue_event`: the store write is
    already committed and a failed publish is logged and swallowed so a
    broken bus can never break the mutation (clients reconcile on
    reconnect or the next chat open).
    """
    try:
        event_bus_module.bus.publish(payload["chatId"], event_type, payload)
    except Exception:  # noqa: BLE001 - a queue event is a hint
        logger.debug("failed to publish %s for chat %s",
                     event_type, payload.get("chatId"), exc_info=True)


def get_chat(chat_id: str) -> dict:
    """Return the chat record plus its messages (oldest first).

    Also carries ``turnRunning`` / ``turnMode`` so clients reconcile
    the turn UI after a chat open or SSE reconnect — a terminal event
    may have been missed while down, and phase events are not replayed
    on stream attach.

    And ``contextUsage``: the latest known context usage for
    the chat, so the UI's context meter survives a refresh or an SSE
    reconnect instead of waiting for the next live ``context_usage``
    event. It is the ``usage`` stored on the last assistant message that
    carries one plus the configured ``contextWindow`` setting,
    with the percent computed the same way the live event computes it
    (``chat_engine._emit_context_usage``). The key is absent when no
    usage is known (new chat, or an endpoint that omits usage): the UI
    hides the meter rather than showing zeros.
    """
    store = paths.get_chat_store()
    chat = store.get_chat(chat_id)
    chat["messages"] = store.list_messages(chat_id)
    # Messages enqueued while a turn runs (oldest first) — the UI
    # renders the queued strip from this payload instead of a separate
    # fetch on every load.
    chat["queued"] = store.list_queued(chat_id)
    _decorate_chat_state(chat_id, chat)
    context_usage = _latest_context_usage(chat["messages"])
    if context_usage is not None:
        chat["contextUsage"] = context_usage
    return chat


def _decorate_chat_state(chat_id: str, chat: dict) -> None:
    """Attach the live-state fields to a chat record (in place).

    ``compactMode``: the resolved compact mode for this record's
    ``compacted`` flags (``"strip"``, ``"placeholder"`` or
    ``"truncate"``), so a client that received the flags on a live
    ``compaction_recorded`` event can tell which mode produced them
    without a settings fetch.

    ``watchPending``: True while the chat's history carries a dangling
    parkable call (a watch subscription or a subagent run — the parked
    turn) — the UI shows the waiting indicator from the server-provided
    flag instead of parsing the history, and keeps the stop affordances
    available.

    ``turnRunning``: whether a turn is currently running for the chat.
    ``turnMode``: its in-flight mode (``"thinking"`` / ``"executing"``;
    the default when no turn runs) — recorded per phase transition.

    ``stopFlagged``: the chat-level stop flag. The UI shows
    the Stop button while the chat is in a stoppable state (a turn is
    running, a watch is pending, or the stop flag is set) — the flag is
    the durable half of that state and survives a restart.

    ``compacted`` flags on messages the API view stripped: the UI
    must still show them — flagged instead of vanished. The stored
    transcript stays whole.
    """
    store = paths.get_chat_store()
    chat["watchPending"] = bool(dangling_parkable_calls(chat["messages"]))
    settings = get_settings()
    chat["compactMode"] = resolve_compact_mode(settings)
    _mark_compacted_messages(store, chat_id, chat["messages"], settings)
    chat["turnRunning"] = turn_manager_module.manager.is_running(chat_id)
    chat["turnMode"] = turn_manager_module.manager.current_mode(chat_id)
    chat["stopFlagged"] = turn_manager_module.manager.is_stop_set(chat_id)


def _mark_compacted_messages(store, chat_id: str, messages: list[dict],
                             settings: dict = None) -> None:
    """Set ``compacted=True`` on messages the API view stripped.

    The flag set is derived from ONE source of truth:
    :func:`~ralphman.chat_engine.compaction_flags.compacted_dropped_view`,
    the same dropped-row/entry derivation the view builder and the live
    ``compaction_recorded`` payload consume, so the refetch flags
    exactly what the live event flags. Per mode: strip flags the
    dropped tool rows, the fully-dropped assistant bubbles (empty
    content, all calls compacted) and the image-stripped user
    messages; placeholder flags the placeholdered tool rows and the
    image-stripped user messages (never assistant bubbles — their
    entries survive); truncate flags every message before the cutoff.
    When the compaction lookup fails (unreadable table) no message is
    flagged rather than breaking the chat view.

    The stored transcript stays whole in every case.
    """
    try:
        compactions = store.list_compactions(chat_id)
    except Exception:  # noqa: BLE001 - no compactions: no flags
        # The fallback stays (no flags rather than a broken
        # chat view), but log so an unreadable table is diagnosable.
        logger.debug("chat view: compaction lookup failed for chat %s",
                     chat_id, exc_info=True)
        return
    mode = resolve_compact_mode(settings)
    dropped = compacted_dropped_view(messages, compactions, mode)
    by_seq = {}
    for message in messages:
        seq = message.get("seq")
        if seq is not None and seq not in by_seq:
            by_seq[seq] = message
    # ``seqs`` is the complete flag set (the shared derivation folds in
    # the strip-mode fully-dropped assistant bubbles, whose wrapper
    # markers the client renders from this flag alone).
    for seq in dropped["seqs"]:
        message = by_seq.get(seq)
        if message is not None:
            message["compacted"] = True


def _latest_context_usage(messages: list[dict]) -> dict | None:
    """Return the latest context usage for the meter, or None.

    Scans the messages newest-first for the last assistant message with
    a usable ``usage`` dict and pairs its prompt token count
    with the configured ``contextWindow`` setting (usage parsed by the
    shared :func:`shared.token_usage.call_usage`). Returns None when no
    message carries usage or the window is not configured, so the UI
    never sees zeros.
    """
    for message in reversed(messages):
        if message.get("role") != "assistant":
            continue
        usage = message.get("usage")
        if not usage:
            continue
        call = call_usage(usage)
        if call is None:
            continue
        try:
            context_window = int(get_settings().get("contextWindow") or 0)
        except ValueError:
            # A corrupt settings file must not break the chat record.
            return None
        if context_window < 1:
            return None
        return {
            "promptTokens": call["prompt"],
            "completionTokens": call["completion"],
            "contextWindow": context_window,
            "percent": round(call["prompt"] * 100 / context_window),
        }
    return None



def rename_chat(chat_id: str, title: str) -> dict:
    """Rename a chat and publish ``chat_updated`` on its SSE channel.

    The single shared rename path: both the auto-classifier and
    the ``chat_rename`` tool must go through this helper so the
    two paths cannot drift. It renames the chat in the store and then
    publishes the updated record on the chat's own bus channel (the same
    channel ``message`` / ``turn_completed`` events use), mirroring the
    board's ``card_updated`` pattern in ``board_api.py``. There is no
    HTTP route: renames originate server-side; the UI only receives.
    """
    chat = paths.get_chat_store().rename_chat(chat_id, title)
    payload = {
        "chatId": chat["id"],
        "title": chat["title"],
    }
    # Publish on the chat's own channel (the open chat's header updates
    # in place) AND on the global "chats" channel: the list can be
    # renamed while the single EventSource is attached elsewhere, and
    # without the global copy the list would only pick the new title
    # up on the next refresh.
    event_bus_module.bus.publish(chat_id, "chat_updated", payload)
    event_bus_module.bus.publish(CHATS_CHANNEL, "chat_updated", payload)
    return chat


#: The global bus channel for chat-list-level events. Any tab
#: can subscribe via ``GET /api/events?channel=chats``; the chat view
#: attaches to it whenever no chat is selected so a reorder in one tab
#: reaches the list in every other tab.
CHATS_CHANNEL = "chats"


def reorder_chat(chat_id: str, position) -> dict:
    """Set a chat's position and publish ``chat_reordered`` globally.

    The HTTP entry point for chat reordering. Validates that
    ``position`` is a number and that the chat is live
    (ValueError -> 400), writes it through the store's ``reorder_chat``
    (ChatNotFoundError -> 404) and then publishes the updated record's
    position on the global ``chats`` bus channel. The live guard is
    route-level: the store stays dumb, and non-live chats have no
    position in the live list.

    Delivery decision: the event goes on ``chats`` ONLY — the client's
    single EventSource is attached to that channel whenever no chat is
    selected, the state a reorder is performed from, so one delivery
    path covers every tab.
    """
    if isinstance(position, bool) or not isinstance(position, (int, float)):
        raise ValueError("Position must be a number.")
    store = paths.get_chat_store()
    if store.get_chat(chat_id)["status"] != "live":
        raise ValueError("Cannot reorder a non-live chat.")
    chat = store.reorder_chat(chat_id, float(position))
    event_bus_module.bus.publish(CHATS_CHANNEL, "chat_reordered", {
        "chatId": chat["id"],
        "position": chat["position"],
    })
    return chat


def delete_chat(chat_id: str) -> None:
    """Delete a chat. Chats with a running turn are rejected (409).

    The client is expected to stop the turn first (``POST /stop``) and then
    delete; rejecting here avoids deleting a chat mid-turn.

    Eager subscription cleanup: the chat's pending watch
    subscriptions are cancelled *before* the chat row is deleted. The
    chat catalogue and the board DB are separate databases, so the
    cancel cannot be in one transaction with the delete; the order
    (cancel first, delete second) means a crash in between leaves
    subscriptions pointing at a live chat (harmless — they fire
    normally) rather than a deleted chat with live subscriptions (the
    orphan leak the sweep's lazy backstop also catches).
    """
    if turn_manager_module.manager.is_running(chat_id):
        raise TurnBusyError("A turn is still running for this chat.")
    # Validate the chat exists before touching the board DB.
    paths.get_chat_store().get_chat(chat_id)
    try:
        paths.get_board_store().cancel_pending_for_chat(chat_id)
    except Exception:  # noqa: BLE001 - the sweep backstop catches orphans
        logger.warning("watch subscription cancel failed for chat %s",
                       chat_id, exc_info=True)
    paths.get_chat_store().delete_chat(chat_id)
    # The row is gone; tell every tab so its catalogue drops the entry
    # (and the selection, when the deleted chat was the open one).
    _publish_catalogue_event("chat_deleted", {"chatId": chat_id})


def ask_agent_card_id(body: dict) -> str:
    """Validate the ``card_id`` field of an ask-agent request body."""
    card_id = body.get("card_id")
    if not isinstance(card_id, str) or not card_id.strip():
        raise ValueError("card_id must be a non-empty string.")
    return card_id.strip()


def ask_agent_card_kind(body: dict) -> str:
    """Validate the ``card_kind`` field of an ask-agent request body."""
    card_kind = body.get("card_kind")
    if card_kind not in ask_agent_templates.OPTION_MAPS:
        raise ValueError(
            "card_kind must be one of: %s." % ", ".join(
                ask_agent_templates.OPTION_MAPS))
    return card_kind


def resolve_ask_agent_card(card_id: str, card_kind: str) -> dict:
    """Return the card/feature record for an ask-agent request.

    The goal store reads the ``cards`` table and the feature store
    the ``features`` table (both via ``paths.get_board_store()``);
    the not-found types are resolved from the same ``board`` module
    object (see :func:`ask_agent_errors`). Propagates the store's
    not-found exception (the route maps it to 404).
    """
    store = paths.get_board_store()
    if card_kind == "goal":
        return store.get_card(card_id)
    return store.get_feature(card_id)


def fill_ask_agent_template(option_id: str, state: str, card_kind: str,
                            card: dict, card_id: str,
                            question_text: str = "") -> str:
    """Return the filled seed message for an option, or raise ValueError.

    ``question_text`` (optional) is the free text the ask-agent menu
    collects for the ``ask-question`` option; when present it is
    appended to the filled template as a separate paragraph so the
    seeded message carries the question itself.
    """
    try:
        options = ask_agent_templates.get_options(card_kind, state)
    except ValueError:
        # The template lookup's error is an implementation detail; the
        # user-facing message below supersedes it.
        raise ValueError(
            "Unknown option %r for %s state %r." % (option_id, card_kind,
                                                    state)) from None
    for option in options:
        if option["id"] == option_id:
            message = ask_agent_templates.fill_template(
                option["template"],
                card.get("title") or "",
                card_id)
            question = (question_text or "").strip()
            if question:
                message = message + "\n\n" + question
            return message
    raise ValueError("Unknown option %r for %s state %r."
                     % (option_id, card_kind, state))


def ask_agent_chat(card_id: str, card_kind: str, option_id: str,
                   question_text: str = "") -> dict:
    """Resolve (or create) the card's chat and seed it with the option.

    The single server-side home of the ask-agent logic; the UI only
    navigates. Steps:

    1. Resolve the card record from the board store (goal -> cards
       table, feature -> features table) to get its real title; the
       not-found types propagate for the route's 404.
    2. Resolve the chat through the card links: the earliest link
       wins, but only if its chat still exists — deleting a chat
       removes its links, so a stale link means a fresh chat.
    3. No live link -> create a chat titled with the card's title
       (the auto-classifier's :func:`~ralphman.chat_support.chat_classifier.is_default_title`
       never matches a real card title, so the seeded chat keeps it)
       and link it to the card.
    4. Fill the option's template with the card's title/id and
       deliver it through the normal send path: an idle chat starts a
       turn; a busy chat enqueues via the queued-messages feature.
       The seeded message is an ordinary user message — no marker, no
       badge.

    Returns ``{"chat_id": ...}``. Raises :class:`ValueError` for an
    unknown option/kind/state and :class:`ChatNotFoundError` when the
    resolved chat vanishes mid-call.
    """
    card = resolve_ask_agent_card(card_id, card_kind)
    state = (card.get("column") if card_kind == "goal"
             else card.get("status"))
    message = fill_ask_agent_template(option_id, state, card_kind,
                                      card, card_id, question_text)
    store = paths.get_chat_store()
    chat_id = None
    # The earliest link wins, but only a chat that still exists counts:
    # chat deletion removes its links, yet a stale row could survive an
    # out-of-band delete — verify before returning to it.
    for link in store.links_for_card(card_id, card_kind):
        try:
            store.get_chat(link["chat_id"])
        except ChatNotFoundError:
            continue
        chat_id = link["chat_id"]
        break
    if chat_id is None:
        chat = store.create_chat(card.get("title") or "")
        store.add_link(chat["id"], card_id, card_kind)
        chat_id = chat["id"]
    # Deliver through the normal send path so the seeded message is an
    # ordinary user message (turn start on an idle chat, queue
    # enqueue on a busy one) and no marker exists anywhere.
    send_chat_message(chat_id, message)
    return {"chat_id": chat_id}


def _detect_chat_shell():
    """Detect the shell the same way the Ralph loop does."""
    from tools.file_tools.run_command import detect_shell
    return detect_shell()


def get_settings() -> dict:
    """Return the current loop settings (defaults merged in)."""
    return paths.get_settings_store().load()


from .watch import (  # noqa: E402 - see the note above
    cancel_watch,
)
from .turns import (  # noqa: E402
    resume_chat_turn,
    send_chat_message,
    stop_chat_turn,
)
from .archive import (  # noqa: E402
    archive_chat,
    list_archived_chats,
    unarchive_chat,
)
from .branch import (  # noqa: E402
    branch_chat,
)
