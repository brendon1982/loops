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

import chat_classifier
import chat_engine
import chats
from chats import ChatNotFoundError
import events as event_bus_module
import paths
import turns as turn_manager_module

# Re-exported so tests (and the handler) can catch a busy chat.
TurnBusyError = turn_manager_module.TurnBusyError

logger = logging.getLogger("ralphman.chat-api")


def list_chats() -> list[dict]:
    """Return the chat catalogue, oldest first."""
    return paths.get_chat_store().list_chats()


def create_chat(title: str = None) -> dict:
    return paths.get_chat_store().create_chat(title)


def get_chat(chat_id: str) -> dict:
    """Return the chat record plus its messages (oldest first).

    Also carries ``turnRunning``: whether a turn is currently running for
    the chat. Clients use it to reconcile the turn UI after an SSE
    reconnect (the terminal event may have been missed while the
    connection was down).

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
    # Goal F3: mark the tool results that were compacted away from the
    # API view so the UI can render a small "compacted" indicator on the
    # bubble. The stored transcript stays whole - this is display-only.
    _mark_compacted_messages(store, chat_id, chat["messages"])
    chat["turnRunning"] = turn_manager_module.manager.is_running(chat_id)
    context_usage = _latest_context_usage(chat["messages"])
    if context_usage is not None:
        chat["contextUsage"] = context_usage
    return chat


def _mark_compacted_messages(store, chat_id: str,
                             messages: list[dict]) -> None:
    """Set ``compacted=True`` on tool messages whose result was stripped.

    Goal F3: the API view drops compacted tool results, but the UI must
    still show them - flagged instead of vanished. The flag is derived
    from the chat's recorded compactions (goal F1's store API); when the
    lookup fails (unreadable table) no message is flagged rather than
    breaking the chat view.
    """
    try:
        compactions = store.list_compactions(chat_id)
    except Exception:  # noqa: BLE001 - no compactions: no flags
        # The fallback stays (no flags rather than a broken
        # chat view), but log so an unreadable table is diagnosable.
        logger.debug("chat view: compaction lookup failed for chat %s",
                     chat_id, exc_info=True)
        return
    compacted_ids = set()
    for compaction in compactions or []:
        try:
            tool_call_ids = compaction.get("tool_call_ids") or []
        except AttributeError:
            continue
        compacted_ids.update(str(t) for t in tool_call_ids)
    if not compacted_ids:
        return
    for message in messages:
        if (message.get("role") == "tool"
                and message.get("tool_call_id") is not None
                and str(message["tool_call_id"]) in compacted_ids):
            message["compacted"] = True


def _latest_context_usage(messages: list[dict]) -> dict | None:
    """Return the latest context usage for the meter, or None.

    Scans the messages newest-first for the last assistant message with
    a usable ``usage`` dict and pairs its prompt token count
    with the configured ``contextWindow`` setting. Returns None when no
    message carries usage or the window is not configured, so the UI
    never sees zeros.
    """
    for message in reversed(messages):
        if message.get("role") != "assistant":
            continue
        usage = message.get("usage")
        if not usage:
            continue
        try:
            prompt_tokens = int(usage.get("prompt_tokens"))
            completion_tokens = int(usage.get("completion_tokens") or 0)
        except (TypeError, ValueError):
            continue
        try:
            context_window = int(get_settings().get("contextWindow") or 0)
        except ValueError:
            # A corrupt settings file must not break the chat record.
            return None
        if context_window < 1:
            return None
        return {
            "promptTokens": prompt_tokens,
            "completionTokens": completion_tokens,
            "contextWindow": context_window,
            "percent": round(prompt_tokens * 100 / context_window),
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
    # in place) AND on the global "chats" channel: the list
    # item can be renamed while the client's single EventSource is
    # attached elsewhere — no chat selected, or a board channel — and
    # without the global copy the list only picked the new title up on
    # the next refresh (e.g. re-selecting the chat). ``chat_reordered``
    # is global-only; this one is dual because the open chat's header
    # also updates in place from the per-chat copy.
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
    ``position`` is a number (ValueError -> 400), writes it through the
    store's ``reorder_chat`` (ChatNotFoundError -> 404) and then
    publishes the updated record's position on the global ``chats``
    bus channel.

    Delivery decision: the event is published on ``chats``
    ONLY, not on the reordered chat's own channel. The client has a
    single EventSource, and the chat view attaches it to the ``chats``
    channel whenever no chat is selected — the state a reorder is
    performed from — so the global channel is the one the client is
    actually listening to. The per-chat publish was dead weight in the
    common case (the open chat's own stream is not where the list
    lives) and dropping it keeps one delivery path instead of two.
    """
    if isinstance(position, bool) or not isinstance(position, (int, float)):
        raise ValueError("Position must be a number.")
    chat = paths.get_chat_store().reorder_chat(chat_id, float(position))
    event_bus_module.bus.publish(CHATS_CHANNEL, "chat_reordered", {
        "chatId": chat["id"],
        "position": chat["position"],
    })
    return chat


def delete_chat(chat_id: str) -> None:
    """Delete a chat. Chats with a running turn are rejected (409).

    The client is expected to stop the turn first (``POST /stop``) and then
    delete; rejecting here avoids deleting a chat mid-turn.
    """
    if turn_manager_module.manager.is_running(chat_id):
        raise TurnBusyError("A turn is still running for this chat.")
    paths.get_chat_store().delete_chat(chat_id)


def send_chat_message(chat_id: str, text: str) -> dict:
    """Validate a message and start a chat turn on a worker thread.

    Returns the chat record. Raises :class:`ValueError` for an empty
    message, :class:`ChatNotFoundError` for an unknown chat and
    :class:`turn_manager_module.TurnBusyError` when a turn is already
    running for the chat.
    """
    text = (text or "").strip()
    if not text:
        raise ValueError("Message must not be empty.")
    # Validate the chat exists before spawning anything.
    store = paths.get_chat_store()
    store.get_chat(chat_id)
    settings = get_settings()
    shell, shell_kind, _shell_label = _detect_chat_shell()

    def run(turn):
        try:
            chat_engine.run_chat_turn(
                store=store,
                chat_id=chat_id,
                user_text=text,
                settings=settings,
                workspace=paths.ROOT_DIR,
                shell=shell,
                shell_kind=shell_kind,
                command_timeout=float(settings["commandTimeout"]),
                max_output=int(settings["maxOutput"]),
                max_tokens=int(settings["maxTokens"]),
                poll_interval=float(settings["pollInterval"]),
                kill_grace_timeout=float(settings["killGraceTimeout"]),
                taskkill_timeout=float(settings["taskkillTimeout"]),
                max_write_size=int(settings["maxWriteSize"]),
                max_edit_hunks=int(settings["maxEditHunks"]),
                query_limit=int(settings["boardQueryLimit"]),
                search_limit=int(settings["boardSearchLimit"]),
                search_skip_dirs=list(settings["searchSkipDirs"]),
                search_context_lines=int(settings["searchContextLines"]),
                search_max_matches=int(settings["searchMaxMatches"]),
                search_line_max_chars=int(settings["searchLineMaxChars"]),
                duplicate_stop_at=int(settings.get("chatDuplicateStopAt", 8)),
                emit=lambda event_type, payload: event_bus_module.bus.publish(
                    chat_id, event_type, payload),
                # Treat a server shutdown like a cancellation: the engine
                # checks this at the loop top and between tool calls, so a
                # turn in flight stops before the chat store is closed.
                should_cancel=lambda: (turn.cancel.is_set()
                                       or turn_manager_module.shutdown_event.is_set()),
            )
            turn.state = "completed"
            # Auto-classify the chat after its first turn: a cheap guard
            # plus a durable-queue publish; the
            # chat consumer thread does the model call, so the turn
            # worker spawns nothing. Failures here must not affect the
            # completed turn either.
            try:
                chat_classifier.maybe_classify_chat(store, chat_id, settings)
            except Exception:  # noqa: BLE001 - never touch the turn
                # Logging discipline: the server does not capture
                # stderr, so the failure must reach the log with a
                # traceback. The turn is already completed; the cheap
                # guard passes on the next turn of the same chat
                # (``classified = 0``), so a lost publish is
                # best-effort retried there — and the startup /
                # watchdog stuck-chat sweep re-enqueues it meanwhile.
                logger.error(
                    "chat classify dispatch %s failed", chat_id,
                    exc_info=True)
        except chat_engine.TurnCancelled:
            # The engine already published turn_cancelled on its exit path.
            turn.state = "cancelled"
        except chats.ChatStoreClosedError as exc:
            # The bounded shutdown drain expired with this worker still
            # running and the store was closed underneath it. The
            # already-persisted messages are intact (add_message commits
            # per message); only the in-flight generation is lost. Log
            # instead of crashing the worker or surfacing a "closed
            # database" error to the user.
            turn.error = str(exc) or exc.__class__.__name__
            turn.state = "error"
            print("chat turn %s stopped during shutdown: %s" % (chat_id, exc),
                  file=sys.stderr, flush=True)
        except Exception as exc:  # noqa: BLE001 - reported via turn state
            turn.error = str(exc) or exc.__class__.__name__
            turn.state = "error"
            event_bus_module.bus.publish(chat_id, "turn_error",
                                         {"chatId": chat_id,
                                          "error": turn.error})

    def on_error(turn, message):
        # Safety net for exceptions that escape run()'s own handling
        # (e.g. BaseException outside the engine's emit path): publish a
        # terminal event so the client's thinking indicator always clears.
        event_bus_module.bus.publish(chat_id, "turn_error",
                                     {"chatId": chat_id, "error": message})

    turn_manager_module.manager.start_turn(chat_id, run, on_error=on_error)
    return store.get_chat(chat_id)


def resume_chat_turn(chat_id: str) -> dict:
    """Run a resume turn for ``chat_id`` from the persisted history.

    The resume entry point the watch dispatcher calls after
    appending a notification message pair: the engine runs from the
    stored history (the pair is already persisted), no user text is
    involved. Raises :class:`ChatNotFoundError` for an unknown chat and
    :class:`turn_manager_module.TurnBusyError` when a turn is already
    running for the chat.

    The engine runs from the persisted history only (``user_text=None``):
    the dispatcher-appended pair is already stored, so the model sees the
    tool result and the turn completes normally. Placeholder injection
    lives in the engine's user path and does not apply here —
    the resume history ends in a matched pair by construction.
    """
    store = paths.get_chat_store()
    store.get_chat(chat_id)  # ChatNotFoundError -> 404
    settings = get_settings()
    shell, shell_kind, _shell_label = _detect_chat_shell()

    def run(turn):
        try:
            chat_engine.run_chat_turn(
                store=store,
                chat_id=chat_id,
                user_text=None,
                settings=settings,
                workspace=paths.ROOT_DIR,
                shell=shell,
                shell_kind=shell_kind,
                command_timeout=float(settings["commandTimeout"]),
                max_output=int(settings["maxOutput"]),
                max_tokens=int(settings["maxTokens"]),
                poll_interval=float(settings["pollInterval"]),
                kill_grace_timeout=float(settings["killGraceTimeout"]),
                taskkill_timeout=float(settings["taskkillTimeout"]),
                max_write_size=int(settings["maxWriteSize"]),
                max_edit_hunks=int(settings["maxEditHunks"]),
                query_limit=int(settings["boardQueryLimit"]),
                search_limit=int(settings["boardSearchLimit"]),
                search_skip_dirs=list(settings["searchSkipDirs"]),
                search_context_lines=int(settings["searchContextLines"]),
                search_max_matches=int(settings["searchMaxMatches"]),
                search_line_max_chars=int(settings["searchLineMaxChars"]),
                duplicate_stop_at=int(settings.get("chatDuplicateStopAt", 8)),
                emit=lambda event_type, payload: event_bus_module.bus.publish(
                    chat_id, event_type, payload),
                should_cancel=lambda: (turn.cancel.is_set()
                                       or turn_manager_module.shutdown_event.is_set()),
            )
            turn.state = "completed"
        except chat_engine.TurnCancelled:
            turn.state = "cancelled"
        except chats.ChatStoreClosedError as exc:
            turn.error = str(exc) or exc.__class__.__name__
            turn.state = "error"
            print("resume turn %s stopped during shutdown: %s"
                  % (chat_id, exc), file=sys.stderr, flush=True)
        except Exception as exc:  # noqa: BLE001 - reported via turn state
            turn.error = str(exc) or exc.__class__.__name__
            turn.state = "error"
            event_bus_module.bus.publish(chat_id, "turn_error",
                                         {"chatId": chat_id,
                                          "error": turn.error})

    turn_manager_module.manager.start_turn(chat_id, run)
    return store.get_chat(chat_id)


def stop_chat_turn(chat_id: str) -> bool:
    """Request cancellation of the running turn. True if one was running."""
    return turn_manager_module.manager.stop_turn(chat_id)


def _detect_chat_shell():
    """Detect the shell the same way the Ralph loop does."""
    from tools.run_command import detect_shell
    return detect_shell()


def get_settings() -> dict:
    """Return the current loop settings (defaults merged in)."""
    return paths.get_settings_store().load()


# --------------------------------------------------------------------------
# HTTP route bodies (moved verbatim out of server.py)
# --------------------------------------------------------------------------

def handle_chats_get(handler, path: str, parsed) -> None:
    """Serve GET /api/chats and /api/chats/<id>."""
    if path == "/api/chats":
        return handler._send_json({"chats": list_chats()})
    if path.startswith("/api/chats/"):
        chat_id = unquote(path[len("/api/chats/"):])
        try:
            return handler._send_json(get_chat(chat_id))
        except ChatNotFoundError as exc:
            return handler._send_error_json(str(exc), 404)
        except ValueError as exc:
            return handler._send_error_json(str(exc), 400)


def handle_chats_post(handler, path: str, parsed) -> None:
    """Serve POST /api/chats, .../messages, .../stop and .../position."""
    if path == "/api/chats":
        try:
            body = json.loads(handler._read_body() or b"{}")
            title = body.get("title", "")
            if not isinstance(title, str):
                raise ValueError("Title must be a string.")
            return handler._send_json(create_chat(title), 201)
        except ValueError as exc:
            return handler._send_error_json(str(exc), 400)
    if path.startswith("/api/chats/") and path.endswith("/messages"):
        chat_id = unquote(path[len("/api/chats/"):-len("/messages")])
        try:
            body = json.loads(handler._read_body() or b"{}")
            text = body.get("text", "")
            if not isinstance(text, str):
                raise ValueError("Message must be a string.")
            chat = send_chat_message(chat_id, text)
            return handler._send_json(chat, 202)
        except ChatNotFoundError as exc:
            return handler._send_error_json(str(exc), 404)
        except TurnBusyError as exc:
            return handler._send_error_json(str(exc), 409)
        except ValueError as exc:
            return handler._send_error_json(str(exc), 400)
    if path.startswith("/api/chats/") and path.endswith("/stop"):
        chat_id = unquote(path[len("/api/chats/"):-len("/stop")])
        try:
            paths.get_chat_store().get_chat(chat_id)
        except ChatNotFoundError as exc:
            return handler._send_error_json(str(exc), 404)
        except ValueError as exc:
            return handler._send_error_json(str(exc), 400)
    if path.startswith("/api/chats/") and path.endswith("/position"):
        chat_id = unquote(path[len("/api/chats/"):-len("/position")])
        try:
            body = json.loads(handler._read_body() or b"{}")
            chat = reorder_chat(chat_id, body.get("position"))
            return handler._send_json(chat)
        except ChatNotFoundError as exc:
            return handler._send_error_json(str(exc), 404)
        except ValueError as exc:
            return handler._send_error_json(str(exc), 400)
    if path.startswith("/api/chats/") and path.endswith("/stop"):
        chat_id = unquote(path[len("/api/chats/"):-len("/stop")])
        try:
            paths.get_chat_store().get_chat(chat_id)
        except ChatNotFoundError as exc:
            return handler._send_error_json(str(exc), 404)
        except ValueError as exc:
            return handler._send_error_json(str(exc), 400)
        if stop_chat_turn(chat_id):
            return handler._send_json({"ok": True, "stopping": True})
        return handler._send_error_json("No turn is running for this chat.", 409)


def handle_chats_delete(handler, path: str, parsed) -> None:
    """Serve DELETE /api/chats/<id>."""
    chat_id = unquote(path[len("/api/chats/"):])
    try:
        delete_chat(chat_id)
        return handler._send_json({"ok": True})
    except ChatNotFoundError as exc:
        return handler._send_error_json(str(exc), 404)
    except TurnBusyError as exc:
        return handler._send_error_json(str(exc), 409)
    except OSError as exc:
        return handler._send_error_json(str(exc), 500)
