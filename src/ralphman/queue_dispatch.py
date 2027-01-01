"""Dispatch of per-chat queued messages when a turn ends.

The queue side (``chats.QueuedMessageOperations``) stores queued
messages in the per-chat database; this module is the lifecycle half:
when a chat's turn ends — success, cancellation (the user pressed
Stop), or failure — the whole queue is drained as ONE turn, so queued
messages actually reach the model.

Design decisions (fixed):

* **Dispatch happens after every terminal state.** After a
  stop-cancelled turn the queue still dispatches: the user explicitly
  queued the message and the UI strip gives them delete as the escape
  hatch. After a failed turn the queue also dispatches, since the
  queue is user intent regardless of why the previous turn broke.
* **Dispatch is a batch drain.** When a dispatch fires, the ENTIRE
  queue is taken in insertion order and delivered as ONE turn: the
  engine's ``user_messages`` seam persists each queued item as a
  distinct user message (never string-joined) ahead of the model loop.
  N queued messages cost one turn, not N. A message enqueued after
  the drain started stays queued for the next turn.
* **The stop flag is cleared at DISPATCH time**, not at enqueue time:
  the queued message counts as "the user has spoken" only when its
  turn actually starts (the same ``manager.clear_stop`` path
  ``send_chat_message`` uses).
* **Watch parking blocks dispatch.** While a watch is pending for the
  chat (a dangling watch call in the history), queued messages are
  NOT dispatched — they wait until the watch fires or is cancelled
  and the resulting turn completes. A message wedged between the
  watch call and its result would break the history's
  well-formedness — the same reason ``send_chat_message`` ENQUEUES
  (rather than spawns) sends while a watch is pending: a parked
  chat's queue is exactly this deferral made durable.
* **Restart durability is left to the user.** Queued rows live in the
  per-chat DB and survive restarts naturally; startup does NOT
  auto-dispatch them. The user sees the queue in the strip and can
  send or delete; the next completed turn of the chat (any terminal
  state) drains the queue in order.

Races: the dispatch goes through the turn manager's own busy check
(``start_turn`` raises :class:`~turns.TurnBusyError`), so if a turn
is somehow in flight the queue is left intact — no message is
dropped. The whole batch is popped only when the spawn is about to
proceed; on a busy or broken start EVERY popped row goes back in its
original order (``_requeue_many``). The pop-all + requeue-all window
runs under ``_dispatch_lock``, which the busy-send path also holds
around its enqueue: a concurrent enqueue can never interleave between
the drain and the requeue and reorder the batch. Lock ordering is
flat (``_dispatch_lock`` and ``_armed_lock`` are never held
simultaneously by one thread), so the two cannot deadlock. The
completion hook runs on the chat's worker thread before it exits, so
the dispatch is handed to a short-lived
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
stays armed: the hook re-registers before it returns. After a batch
drain the queue is normally empty, so the chain-stop path (empty
queue → no re-arm) applies naturally.

Stdlib only.
"""

from __future__ import annotations

import logging
import threading

from ralphman import paths
from ralphman.chat_support import turns as turn_manager_module
from ralphman.shared.clock import get_clock

logger = logging.getLogger("ralphman.queue-dispatch")


def _publish_drained(chat_id: str) -> None:
    """Best-effort ``queue_drained`` publish on the chat's own channel.

    Fires after a successful batch drain so every open strip clears in
    place without refetching. The requeue-on-failure paths
    deliberately do NOT publish: the rows go back into the queue (with
    NEW ids — the re-insert re-assigns them, which is harmless because
    no queue event ever referenced the old ones), and the client's
    reconnect / reconcile refetches are the backstop for a missed
    event. ``chat_api`` is imported lazily: it imports this module's
    dispatch lock, so a module-level edge would close the cycle. A
    failed publish is swallowed: the drain is committed.
    """
    try:
        import ralphman.chat_api as chat_api
        chat_api._publish_queue_event("queue_drained", {"chatId": chat_id})
    except Exception:  # noqa: BLE001 - a queue event is a hint
        logger.debug("failed to publish queue_drained for chat %s",
                     chat_id, exc_info=True)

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

# Serialises a whole dispatch: the busy / watch guards, the drain,
# the spawn, and the requeue-on-failure run as one critical section,
# and the busy-send path in ``send_chat_message`` holds it around its
# ``store.enqueue`` so an enqueue can never slip between the drain
# and a failed dispatch's requeue (which would reorder the batch).
# Never held together with ``_armed_lock`` — flat lock order.
_dispatch_lock = threading.Lock()


def _worker_alive(turn) -> bool:
    """True while the completing worker thread has not exited yet.

    The worker thread object is the authoritative liveness signal
    (same convention as the watch dispatcher's delivery mixin).
    """
    thread = getattr(turn, "thread", None) if turn is not None else None
    return thread is not None and thread.is_alive()


def _drain_all(store, chat_id: str) -> list:
    """Remove and return EVERY queued record in insertion order.

    Delegates to the shared helper :meth:`chats.QueuedMessageOperations.
    drain_queued` — the ONE persist-and-deliver step for the batch
    drain and the mid-turn injection — and keeps the requeue recovery
    and the dispatch-window locking in this module.

    The drain and the worker start are NOT atomic: the start's
    ``TurnBusyError`` guard plus :data:`_dispatch_lock` (held by the
    caller across the drain) are what make the sequence safe — on a
    busy or broken start the records are re-inserted (see
    :func:`_requeue_many`) so no message is lost.
    """
    return store.drain_queued(chat_id)



def _requeue_many(store, chat_id: str, items: list) -> None:
    """Re-insert popped records at the FRONT of the queue, in order.

    Best-effort recovery for the race window between the drain and
    the turn start: if the start was rejected (a turn slipped in) the
    rows go back in their original order so no message is lost. The
    caller holds :data:`_dispatch_lock` across the whole window, and
    the busy-send path enqueues under the same lock — so nothing can
    append between the drain and the requeue, and re-enqueueing one
    by one in order restores the exact batch order. The re-inserts
    re-assign the row ids, which is harmless — the queue's order is
    insertion order and nothing else referenced the old ids (the UI
    strip refetches the list). A failed re-insert is logged at
    warning with the row id so the loss is at least diagnosable.
    """
    for item in items:
        try:
            store.enqueue(chat_id, item["text"], item.get("attachments"))
        except Exception:  # noqa: BLE001 - the row is gone; report loudly
            logger.warning("queued message re-insert failed for chat %s "
                           "(row id %s)", chat_id, item.get("id"),
                           exc_info=True)


def _watch_pending(store, chat_id: str) -> bool:
    """True while the chat's history carries a dangling parkable call.

    The deferral keys on the parkable-call seam
    (:mod:`chat_engine.park`) — the watch tools are the registry's
    current members, so the guard is unchanged for watches today.
    """
    try:
        from ralphman.chat_engine.park import dangling_parkable_calls
        messages = store.list_messages(chat_id)
    except Exception:  # noqa: BLE001 - an unreadable chat is not parked
        logger.debug("watch-pending check failed for chat %s",
                     chat_id, exc_info=True)
        return False
    return bool(dangling_parkable_calls(messages))


def dispatch_queued(store, chat_id: str, spawn) -> bool:
    """Dispatch the queue's ENTIRE contents as one turn, if possible.

    ``spawn(chat_id, store, items)`` starts the turn worker with the
    drained batch — ``items`` is the list of queue records
    (``{"id", "text", "created", "attachments"}``) in insertion order,
    delivered as distinct user messages in one turn (the caller
    supplies the send path's turn-spawn machinery so the engine
    plumbing cannot drift between the two). Returns True when a turn
    was started.

    The queued messages count as "the user has spoken" AT DISPATCH
    TIME: the chat-level stop flag is cleared once for the whole
    batch when its turn actually starts, not when the messages were
    enqueued. Dispatch is skipped — and the queue left intact — when
    a turn is running for the chat or a watch is pending.

    The busy / watch guards, the drain, the spawn, and the
    requeue-on-failure all run under :data:`_dispatch_lock` (which
    the busy-send enqueue path also takes around its ``enqueue``),
    so an enqueue racing this window lands either before the drain
    (part of the batch) or after it (queued for the next turn) —
    never between the drain and the requeue.
    """
    manager = turn_manager_module.manager
    with _dispatch_lock:
        if manager.is_running(chat_id):
            # The busy guard: a turn is somehow in flight (the
            # completion hook fired while another start won the race).
            # Leave the queue intact; do not drop messages.
            return False
        if _watch_pending(store, chat_id):
            # Parked: queued messages wait until a parkable call is
            # delivered (or cancelled) and the resulting turn
            # completes.
            return False
        items = _drain_all(store, chat_id)
        if not items:
            return False
        try:
            # One clear for the whole batch: the drain counts as "the
            # user has spoken" once, not once per message.
            manager.clear_stop(chat_id)
            spawn(chat_id, store, items)
        except turn_manager_module.TurnBusyError:
            # The race guard: a turn slipped in between the readiness
            # check and the start. Every popped row goes back in its
            # original order — the queue is user intent and is never
            # dropped by a race.
            _requeue_many(store, chat_id, items)
            logger.debug("queued dispatch for chat %s deferred: turn "
                         "busy", chat_id)
            return False
        except Exception:  # noqa: BLE001 - the spawn failed; keep the rows
            _requeue_many(store, chat_id, items)
            logger.warning("queued dispatch spawn failed for chat %s",
                           chat_id, exc_info=True)
            return False
    _publish_drained(chat_id)
    return True


def _spawn_queued(chat_id: str, store, items: list) -> None:
    """Start the queued batch's turn via the send path's machinery.

    ``items`` (the drained queue records, in insertion order) rides
    to the engine's ``user_messages`` seam through ``_spawn_turn``
    exactly as a direct send carries its own text and attachments —
    the batch runs through the identical engine plumbing. ``text`` is
    unused when ``queued_items`` carries the batch.

    Imported lazily: ``chat_api.turns`` imports this module (the
    enqueue path arms the dispatcher), so the reverse edge must not
    be a module-level cycle.
    """
    from ralphman.chat_api import _detect_chat_shell, get_settings
    from ralphman.chat_api.turns import _spawn_turn
    shell, shell_kind, shell_label = _detect_chat_shell()
    _spawn_turn(chat_id, store, "", get_settings(), shell, shell_kind,
                shell_label, queued_items=items)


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
