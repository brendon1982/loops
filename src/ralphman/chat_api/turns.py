"""Chat turn entry points: send, resume, stop.

Extracted from the package facade (``chat_api/__init__``) to keep
file-size guardrail. The turn worker plumbing (the shared
``run_chat_turn`` kwargs block and the terminal-state handling) lives
here too; ``chat_api`` re-exports the public names so the route
handlers and tests keep working.
"""

from __future__ import annotations

import logging
import sys

from ralphman.chat_support import chat_classifier
import ralphman.chat_engine as chat_engine
from ralphman.chat_engine.park import dangling_parkable_calls
import ralphman.chats as chats
import ralphman.events as event_bus_module
import ralphman.paths as paths
import ralphman.queue_dispatch as queue_dispatch
from ralphman.chat_support import turns as turn_manager_module

from . import status as chat_api_status

logger = logging.getLogger("ralphman.chat-api")


def _run_engine_turn(store, chat_id: str, text, settings, shell,
                     shell_kind, turn, shell_label=None,
                     attachments=None, user_messages=None) -> None:
    """Run one engine turn with the shared kwargs block.

    The single call site for ``chat_engine.run_chat_turn``: both the
    user-message path (``send_chat_message``) and the dispatcher's
    resume path (``resume_chat_turn``) go through here so the engine
    settings cannot drift between the two. ``user_messages`` is the
    queue dispatcher's batch-delivery seam (a list of
    ``{"text": ..., "attachments": ...}`` dicts, persisted as distinct
    user messages in one turn); it replaces ``text`` when given (the
    engine requires ``user_text`` as a keyword but ignores it on the
    batch path; the single-text arguments are passed as ``None``).
    """
    batch = bool(user_messages)
    kwargs = dict(
        store=store,
        chat_id=chat_id,
        user_text=text,
        settings=settings,
        workspace=paths.ROOT_DIR,
        shell=shell,
        shell_kind=shell_kind,
        shell_label=shell_label,
        command_timeout=float(settings["commandTimeout"]),
        max_output=int(settings["maxOutput"]),
        max_tokens=int(settings["maxTokens"]),
        poll_interval=float(settings["pollInterval"]),
        kill_grace_timeout=float(settings["killGraceTimeout"]),
        taskkill_timeout=float(settings["taskkillTimeout"]),
        max_write_size=int(settings["maxWriteSize"]),
        max_edit_hunks=int(settings["maxEditHunks"]),
        read_image_max_size=int(settings["readImageMaxSizeMB"]) * 1024 * 1024,
        query_limit=int(settings["boardQueryLimit"]),
        search_limit=int(settings["boardSearchLimit"]),
        # The board/feature tool total-char ceiling; ``None``
        # (explicitly unconfigured) disables it — resolved tolerant
        # like the compactSummaryMaxChars value below.
        max_board_tool_chars=(
            int(settings["boardToolMaxChars"])
            if settings.get("boardToolMaxChars") is not None else None),
        search_skip_dirs=list(settings["searchSkipDirs"]),
        search_context_lines=int(settings["searchContextLines"]),
        search_max_matches=int(settings["searchMaxMatches"]),
        search_line_max_chars=int(settings["searchLineMaxChars"]),
        # The compact tool's summary cap (``compactSummaryMaxChars``) is
        # resolved by the engine from ``settings`` itself (tolerant: a
        # missing/invalid value keeps the tool module's default cap).
        user_attachments=attachments,
        emit=lambda event_type, payload: event_bus_module.bus.publish(
            chat_id, event_type, payload),
        # Mirror the engine's in-flight phase into the turn manager so
        # the getChat record carries ``turnMode``: a chat opened
        # mid-turn shows the CURRENT mode without waiting for the next
        # phase event.
        set_mode=lambda mode: turn_manager_module.manager.set_turn_mode(
            chat_id, mode),
        # Treat a server shutdown like a cancellation: the engine
        # checks this at the loop top and between tool calls, so a
        # turn in flight stops before the chat store is closed.
        should_cancel=lambda: (turn.cancel.is_set()
                               or turn_manager_module.shutdown_event.is_set()),
    )
    # Mid-turn injection seams: messages queued while this turn runs
    # are picked up at the engine's injection boundaries (loop top,
    # after each complete tool batch) instead of waiting for the
    # end-of-turn dispatch. The drain is the store's shared delivery
    # helper (same one the end-of-turn dispatcher uses); the engine
    # receives it injected — it cannot import the queue side directly.
    # The injection counts as "the user has spoken": the stop flag is
    # cleared once per injected batch, the same rule the dispatch-time
    # clear follows.
    kwargs["drain_queued"] = lambda: store.drain_queued(chat_id)
    kwargs["clear_stop_flag"] = (
        lambda: turn_manager_module.manager.clear_stop(chat_id))
    if batch:
        # The batch seam supersedes the single-text channel: the
        # batch's messages are persisted in order before the model
        # loop, so the text/attachments are neutralised here rather
        # than risk the engine treating the turn as a resume.
        kwargs["user_messages"] = user_messages
        kwargs["user_text"] = None
        kwargs["user_attachments"] = None
    chat_engine.run_chat_turn(**kwargs)


def _handle_turn_error(turn, chat_id: str, exc) -> None:
    """Record a turn failure on the turn object and publish the event.

    The failure is logged with its traceback: the turn state and the
    bus event are in-memory only — without the log record a failed
    turn (e.g. a watch-resume turn that cannot start its engine call)
    leaves no trace anywhere diagnosable.
    """
    turn.error = str(exc) or exc.__class__.__name__
    turn.state = "error"
    logger.error("chat turn failed for chat %s: %s", chat_id, turn.error,
                 exc_info=exc)
    event_bus_module.bus.publish(chat_id, "turn_error",
                                 {"chatId": chat_id,
                                  "error": turn.error})


def send_chat_message(chat_id: str, text: str,
                      attachments: list = None) -> dict:
    """Validate a message and start a chat turn on a worker thread.

    When a turn is already running for the chat — or the chat is
    parked on a watch call — the message is enqueued instead —
    attachments included — and returned with the chat record; the
    queue is drained when the running turn ends by the queue
    dispatcher (:mod:`queue_dispatch`). While parked the dispatch is
    deferred (the dispatcher's watch guard): the row waits in the
    queue until the watch fires or is cancelled and the resulting
    turn completes. Raises :class:`ValueError` for an empty message
    and :class:`ChatNotFoundError` for an unknown chat. The stop
    flag is deliberately NOT cleared on the enqueue path: a queued
    message is not a user action on the running turn, and the flag
    clear belongs to dispatch time.
    """
    # Lazy: the facade (``chat_api/__init__``) re-exports this
    # module's public names at the bottom of the file, so a
    # module-level import of the package here would be circular.
    import ralphman.chat_api as chat_api

    text = (text or "").strip()
    # Attachments are validated by the route handler; an empty list is
    # normalised to None so the stored message carries no attachments
    # column payload.
    attachments = attachments or None
    if not text and not attachments:
        raise ValueError("Message must not be empty.")
    # Validate the chat exists before spawning anything.
    store = paths.get_chat_store()
    record = store.get_chat(chat_id)
    # A non-live chat (archived or do_later) that receives a message
    # is promoted to live first: the send is an explicit user action
    # on the chat, so it returns the chat to the live list. The store
    # ops and the ``chats`` channel publishes ride the shared API
    # helpers (``chat_api.unarchive_chat`` /
    # ``chat_api_status.undo_later_chat``) so the event shape never
    # drifts with the status that was left behind.
    if record["status"] == "archived":
        chat_api.unarchive_chat(chat_id)
    elif record["status"] == "do_later":
        chat_api_status.undo_later_chat(chat_id)
    # A running turn means this message joins the chat's queue instead
    # of spawning a second turn. The attachments ride the queue row
    # (stored in the same JSON format as ``messages.attachments``) and
    # reach the dispatched turn through the dispatcher's spawn call.
    # The chat-level stop flag is NOT cleared here — clearing happens
    # at dispatch time so a stopped chat does not resume from the
    # queue on its own. The queue dispatcher is armed so the busy
    # turn's completion dispatches this message (see queue_dispatch).
    # The enqueue runs under the dispatcher's dispatch lock: the
    # dispatch drains the whole queue and, on a failed spawn,
    # re-inserts every popped row — this enqueue must not interleave
    # inside that window and reorder the batch. A turn that starts
    # after this point (the drain won the race) leaves the message
    # queued for the next turn, which is correct.
    # Watch parking takes the SAME enqueue path: the chat's history
    # carries a dangling watch call, and a user message must not be
    # wedged between the call and its result — so it joins the queue
    # instead of spawning a turn. The dispatcher's watch guard
    # defers the drain while parked; the row waits until the watch
    # fires or is cancelled and the resulting turn completes.
    if (turn_manager_module.manager.is_running(chat_id)
            or queue_dispatch._watch_pending(store, chat_id)):
        with queue_dispatch._dispatch_lock:
            record = store.enqueue(chat_id, text, attachments)
        queue_dispatch.arm_queue_dispatch(chat_id)
        # Push-driven strip: announce the enqueued row on the chat's
        # own channel so the open strip appends it in place instead of
        # refetching. Best-effort (the enqueue itself is committed).
        chat_api._publish_queue_event("queued", {
            "chatId": chat_id,
            "id": record["id"],
            "text": record["text"],
            "created": record["created"],
            "attachments": record.get("attachments"),
        })
        return store.get_chat(chat_id)
    # A user message is an explicit user action — it clears
    # the chat-level stop flag (the user has spoken; the loop is theirs
    # to restart). The message is accepted even while the flag is set.
    turn_manager_module.manager.clear_stop(chat_id)
    settings = chat_api.get_settings()
    shell, shell_kind, shell_label = chat_api._detect_chat_shell()
    _spawn_turn(chat_id, store, text, settings, shell, shell_kind,
                shell_label, attachments=attachments)
    return store.get_chat(chat_id)


def _spawn_turn(chat_id: str, store, text: str, settings: dict, shell,
                shell_kind: str, shell_label: str = None,
                attachments: list = None,
                queued_items: list = None) -> None:
    """Start the chat turn worker for ``text`` (send + dispatch shared).

    The machinery ``send_chat_message`` uses to start a turn, minus
    the enqueue path: the queued-message dispatcher calls it after a
    turn ends (see :mod:`queue_dispatch`) so a queued message runs
    through the exact same engine plumbing, event emission, and
    cancellation handling as a directly-sent message. The stop-flag
    clear and the watch-pending guard are NOT done here — both are
    the caller's responsibility (the send path clears the flag before
    calling; the dispatch path guards on the watch before calling).

    Raises :class:`chat_support.turns.TurnBusyError` when a turn is somehow already
    running for the chat (callers pre-check; the manager's own check
    is the race guard — nothing is lost because the queued row is
    removed from the queue only after this call returns).

    ``queued_items`` is the queue dispatcher's batch: a non-empty list
    of ``{"text": ..., "attachments": ...}`` dicts runs as ONE turn
    whose user messages are the queued items in order (the engine's
    ``user_messages`` seam); ``text`` is then unused.
    """

    def run(turn):
        try:
            _run_engine_turn(store, chat_id, text, settings, shell,
                             shell_kind, turn, shell_label=shell_label,
                             attachments=attachments,
                             user_messages=queued_items)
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
            _handle_turn_error(turn, chat_id, exc)

    def on_error(turn, message):
        # Safety net for exceptions that escape run()'s own handling
        # (e.g. BaseException outside the engine's emit path): publish a
        # terminal event so the client's thinking indicator always clears.
        event_bus_module.bus.publish(chat_id, "turn_error",
                                     {"chatId": chat_id, "error": message})

    turn_manager_module.manager.start_turn(chat_id, run, on_error=on_error)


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
    import ralphman.chat_api as chat_api

    store = paths.get_chat_store()
    store.get_chat(chat_id)  # ChatNotFoundError -> 404
    settings = chat_api.get_settings()
    shell, shell_kind, shell_label = chat_api._detect_chat_shell()

    def run(turn):
        try:
            _run_engine_turn(store, chat_id, None, settings, shell,
                             shell_kind, turn, shell_label=shell_label)
            turn.state = "completed"
        except chat_engine.TurnCancelled:
            turn.state = "cancelled"
        except chats.ChatStoreClosedError as exc:
            turn.error = str(exc) or exc.__class__.__name__
            turn.state = "error"
            print("resume turn %s stopped during shutdown: %s"
                  % (chat_id, exc), file=sys.stderr, flush=True)
        except Exception as exc:  # noqa: BLE001 - reported via turn state
            _handle_turn_error(turn, chat_id, exc)

    turn_manager_module.manager.start_turn(chat_id, run)
    return store.get_chat(chat_id)


def stop_chat_turn(chat_id: str) -> bool:
    """Stop the chat: cancel the running turn AND set the chat-level flag.

    Stop is chat-level, not turn-level. Cancelling the current
    turn object alone cannot halt a watch-driven chat — the dispatcher
    creates a brand-new turn for every fired subscription — so the
    durable per-chat stop flag is set too: the dispatcher checks it
    before starting any resume turn and suppresses delivery while it
    is set. The flag is cleared only by an explicit user action (a new
    message or cancel-watch), never automatically.

    Returns True whenever the chat is in a stoppable state: a turn is
    running, a watch is pending (the dangling watch call), or the stop
    flag is already set (a repeat stop is a no-op success, not a 409).

    A stop during a turn gap or while parked emits no terminal event
    (`turn_cancelled` only fires for a cancelled running turn); clients
    reconcile their composer state from the chat record instead.
    """
    manager = turn_manager_module.manager
    stopped = manager.stop_turn(chat_id)
    if stopped:
        manager.set_stop(chat_id)
        return True
    if manager.is_stop_set(chat_id):
        # A repeat stop is a no-op success, not a 409.
        return True
    # The gap between resume turns: no turn is running, but a watch is
    # pending (the chat's history carries a dangling watch call) — the
    # chat is stoppable and the flag now suppresses the next resume.
    # A chat with nothing to stop (no turn, no watch, no flag) is NOT
    # stoppable: the flag is only set when there is something to
    # suppress, so a plain Stop on an idle chat stays a 409.
    try:
        messages = paths.get_chat_store().list_messages(chat_id)
    except Exception:  # noqa: BLE001 - an unreadable chat is not stoppable
        return False
    if dangling_parkable_calls(messages):
        manager.set_stop(chat_id)
        return True
    return False
