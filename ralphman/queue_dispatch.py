"""Dispatch of per-chat queued messages when a turn ends.

The queue side (``chats.QueuedMessageOperations``) stores queued
messages in the per-chat database; this module is the lifecycle half:
when a chat's turn ends — success, cancellation (the user pressed
Stop), or failure — the head of the queue is dispatched as a new
turn, so queued messages actually reach the model.

Design decisions (fixed):

* **Dispatch happens after every terminal state.** After a
  stop-cancelled turn the queue still dispatches: the user explicitly
  queued the message and the UI strip gives them delete as the escape
  hatch. After a failed turn the queue also dispatches, since the
  queue is user intent regardless of why the previous turn broke.
* **The stop flag is cleared at DISPATCH time**, not at enqueue time:
  the queued message counts as "the user has spoken" only when its
  turn actually starts (the same ``manager.clear_stop`` path
  ``send_chat_message`` uses).
* **Watch parking blocks dispatch.** While a watch is pending for the
  chat (a dangling watch call in the history), queued messages are
  NOT dispatched — they wait until the watch fires or is cancelled
  and the resulting turn completes. A message wedged between the
  watch call and its result would break the history's
  well-formedness, the same reason ``send_chat_message`` rejects
  sends while a watch is pending.
* **Restart durability is left to the user.** Queued rows live in the
  per-chat DB and survive restarts naturally; startup does NOT
  auto-dispatch them. The user sees the queue in the strip and can
  send or delete; the next completed turn of the chat (any terminal
  state) drains the queue in order.

Races: the dispatch goes through the turn manager's own busy check
(``start_turn`` raises :class:`~turns.TurnBusyError`), so if a turn
is somehow in flight the queue is left intact — no message is
dropped. The queue row is removed only after the turn worker started
successfully; on a busy or broken start the row goes back to the
front of the queue. The completion hook runs on the chat's worker
thread before it exits, so the dispatch is handed to a short-lived
dispatch thread that waits for the worker to exit (bounded) —
starting a turn from the dying worker's own thread would race its
completion handling (the same rule the watch dispatcher's delivery
mixin follows).

Registration: the manager's completion hooks are one-shot and per
chat, and the queue is not observable at turn-start time, so the
dispatcher arms itself from inside its own hook — a hook registered
at one completion fires at the next completion of the same chat.
Arming is deduplicated per chat (an in-memory set guarded by a
lock): the enqueue path may arm repeatedly, but exactly one hook is
registered per chat at a time. ``send_chat_message``'s enqueue path
arms the chat at enqueue time, so the busy turn that ends always
has the hook waiting; a message enqueued through any other path (or
while no hook is armed) is dispatched by the chat's next completed
turn. A queue left non-empty by the busy or watch-pending guards
stays armed: the hook re-registers before it returns.

Stdlib only.
"""

from __future__ import annotations

import logging
import threading

import paths
import turns as turn_manager_module
from shared.clock import get_clock

logger = logging.getLogger("ralphman.queue-dispatch")

# Chats whose completion hook is currently registered with the turn
# manager. The manager's hooks are one-shot, and ``send_chat_message``
# may enqueue several messages into one busy turn — without this set
# every enqueue would append a duplicate callback, and at the turn's
# end the duplicates would dispatch the same queue head multiple
# times. Guarded by ``_armed_lock`` (also held across the
# register-then-dispatch step in the completion hook, so a dispatch
# that re-arms can never be lost to an interleaved enqueue arm).
_armed: set[str] = set()
_armed_lock = threading.Lock()


def _worker_alive(turn) -> bool:
    """True while the completing worker thread has not exited yet.

    The worker thread object is the authoritative liveness signal
    (same convention as the watch dispatcher's delivery mixin).
    """
    thread = getattr(turn, "thread", None) if turn is not None else None
    return thread is not None and thread.is_alive()


def _pop_head(store, chat_id: str):
    """Remove and return the queue's head record, or ``None``.

    The pop and the worker start are NOT atomic: a turn could slip in
    between the two. The start's ``TurnBusyError`` guard is what makes
    the sequence safe — on a busy chat the row is re-inserted (see
    :func:`_requeue_head`) so no message is lost.
    """
    queue = store.list_queued(chat_id)
    if not queue:
        return None
    head = queue[0]
    store.delete_queued(chat_id, head["id"])
    return head


def _requeue_head(store, chat_id: str, head: dict) -> None:
    """Put a popped head back at the front of the queue.

    Best-effort recovery for the race window between the pop and the
    turn start: if the start was rejected (a turn slipped in) the row
    goes back so the message is never lost. The re-insert re-assigns
    the row id, which is harmless — the queue's order is insertion
    order and nothing else referenced the old id (the UI strip
    refetches the list). A failed re-insert is logged at warning with
    the row id so the loss is at least diagnosable.
    """
    try:
        store.enqueue(chat_id, head["text"], head.get("attachments"))
    except Exception:  # noqa: BLE001 - the row is gone; report loudly
        logger.warning("queued message re-insert failed for chat %s "
                       "(row id %s)", chat_id, head.get("id"),
                       exc_info=True)


def _watch_pending(store, chat_id: str) -> bool:
    """True while the chat's history carries a dangling watch call."""
    try:
        from chat_engine.context import _dangling_watch_calls
        messages = store.list_messages(chat_id)
    except Exception:  # noqa: BLE001 - an unreadable chat is not a watch
        logger.debug("watch-pending check failed for chat %s",
                     chat_id, exc_info=True)
        return False
    return bool(_dangling_watch_calls(messages))


def dispatch_queued(store, chat_id: str, spawn) -> bool:
    """Dispatch the queue's head message as a new turn, if possible.

    ``spawn(chat_id, store, text, attachments)`` starts the turn
    worker — the caller supplies the send path's turn-spawn machinery
    so the engine plumbing cannot drift between the two. The queued
    item's attachments (or ``None``) ride along exactly as a direct
    send carries them. Returns True when a turn was started.

    The queued message counts as "the user has spoken" AT DISPATCH
    TIME: the chat-level stop flag is cleared when the message's turn
    actually starts, not when it was enqueued. Dispatch is skipped —
    and the queue left intact — when a turn is running for the chat
    or a watch is pending.
    """
    manager = turn_manager_module.manager
    if manager.is_running(chat_id):
        # The busy guard: a turn is somehow in flight (the completion
        # hook fired while another start won the race). Leave the
        # queue intact; do not drop messages.
        return False
    if _watch_pending(store, chat_id):
        # Watch parking: queued messages wait until the watch fires
        # or is cancelled and the resulting turn completes.
        return False
    head = _pop_head(store, chat_id)
    if head is None:
        return False
    try:
        manager.clear_stop(chat_id)
        spawn(chat_id, store, head["text"], head.get("attachments"))
    except turn_manager_module.TurnBusyError:
        # The race guard: a turn slipped in between the readiness
        # check and the start. The row goes back — the queue is user
        # intent and is never dropped by a race.
        _requeue_head(store, chat_id, head)
        logger.debug("queued dispatch for chat %s deferred: turn busy",
                     chat_id)
        return False
    except Exception:  # noqa: BLE001 - the spawn failed; keep the row
        _requeue_head(store, chat_id, head)
        logger.warning("queued dispatch spawn failed for chat %s",
                       chat_id, exc_info=True)
        return False
    return True


def _spawn_queued(chat_id: str, store, text: str,
                  attachments: list = None) -> None:
    """Start the queued message's turn via the send path's machinery.

    The attachments (if any) are passed to ``_spawn_turn`` the same
    way ``send_chat_message`` passes them on a direct send — the
    queued item runs through the identical engine plumbing.

    Imported lazily: ``chat_api_turns`` imports this module (the
    enqueue path arms the dispatcher), so the reverse edge must not
    be a module-level cycle.
    """
    from chat_api import _detect_chat_shell, get_settings
    from chat_api_turns import _spawn_turn
    shell, shell_kind, _shell_label = _detect_chat_shell()
    _spawn_turn(chat_id, store, text, get_settings(), shell, shell_kind,
                attachments=attachments)


def _on_complete(chat_id: str, turn) -> None:
    """The registered completion callback (one-shot per chat).

    Fires on the chat's worker thread regardless of the terminal
    state (``completed`` / ``cancelled`` / ``error``): the queue is
    user intent and dispatches after every outcome.
    """
    # One live hook per chat: the manager fired (and cleared) our
    # registration, so the chat is disarmed now. Re-arm before the
    # dispatch step under the arming lock, so an enqueue racing on
    # another thread can neither register a duplicate hook nor be
    # missed by our re-arm.
    with _armed_lock:
        _armed.discard(chat_id)
    store = paths.get_chat_store()
    try:
        queue = store.list_queued(chat_id)
    except Exception:  # noqa: BLE001 - the chat is gone; nothing to do
        logger.debug("queue dispatch skipped for chat %s", chat_id,
                     exc_info=True)
        return
    if not queue:
        # Chain stops here: nothing queued, nothing to re-arm.
        with _armed_lock:
            _armed.discard(chat_id)
        return
    # Keep the chain alive BEFORE dispatching: whatever happens to
    # the dispatched turn, its end fires this hook again and the
    # next queued message is considered — including the case where
    # this dispatch is deferred (busy / watch-pending).
    with _armed_lock:
        _armed.add(chat_id)
    turn_manager_module.manager.on_complete(chat_id, _on_complete)
    # Starting a turn from the dying worker's thread would race its
    # completion handling (and on some platforms join the dying
    # worker). Hand the dispatch to a short-lived thread that waits
    # for the worker to exit, then dispatches — the queue must not
    # wait for a completion hook that may never come (the
    # watch-parked chat ends its last turn right here).
    threading.Thread(
        target=_wait_and_dispatch,
        args=(chat_id, turn),
        name="ralphman-queue-dispatch-%s" % chat_id,
        daemon=True).start()



def _wait_and_dispatch(chat_id: str, turn) -> None:
    """Wait for the completing worker to exit, then dispatch the queue.

    Bounded wait: the worker is in its completion-handling tail and
    exits promptly; the deadline only prevents an infinite park if
    the worker wedges (the re-armed hook covers a later turn end).
    """
    # Timing runs through the clock seam (``shared/clock.py``) so a
    # test can inject a virtual clock; under ``RealClock`` the wait
    # is byte-identical to direct ``time`` calls.
    clock = get_clock()
    deadline = clock.monotonic() + 5.0
    while clock.monotonic() < deadline and _worker_alive(turn):
        clock.sleep(0.01)
    try:
        store = paths.get_chat_store()
        dispatch_queued(store, chat_id, _spawn_queued)
    except Exception:  # noqa: BLE001 - the chat is gone; nothing to do
        logger.debug("deferred queue dispatch failed for chat %s",
                     chat_id, exc_info=True)


def arm_queue_dispatch(chat_id: str) -> None:
    """Arm the queue dispatcher for ``chat_id`` (deduplicated).

    Called from ``send_chat_message``'s enqueue path so the busy
    turn that ends always has the hook waiting. The manager's hooks
    are one-shot, so a chat whose hook is already armed is skipped:
    exactly one completion callback is registered per chat, which is
    what makes the dispatched queue drain exactly once per message.
    """
    with _armed_lock:
        if chat_id in _armed:
            return
        _armed.add(chat_id)
    turn_manager_module.manager.on_complete(chat_id, _on_complete)
