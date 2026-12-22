#!/usr/bin/env python3
"""Delivery mixin: per-chat serialization of watch notifications.

:class:`DeliveryMixin` turns a fired subscription into a notification
message pair (an assistant message carrying a copy of the watch tool
call with a fresh call_id, then the ``tool``-role result) appended to
the target chat, followed by a resume turn request. When the chat has
a turn in flight the pair waits in a per-chat pending queue and is
delivered when the turn completes (``TurnBusyError`` becomes a queue
instead of a rejection). Every append publishes a ``message`` event
(the same event the turn engine emits), so an open chat view renders
the result live; the degrade rollback un-appends silently. The
queued-delivery drain machinery lives in the sibling
:mod:`~ralphman.watch_dispatcher.delivery_drain` module and the
delivery replay in :mod:`~ralphman.watch_dispatcher.replay`.
"""

from __future__ import annotations

import logging
import sys
import threading
import time

from shared.clock import RealClock

from ._common import turn_manager_module
from . import message_text

try:
    from ralphman.chat_engine.park import dangling_parkable_calls
except ImportError:  # running with ralphman/ itself on sys.path (server)
    from chat_engine.park import dangling_parkable_calls

logger = logging.getLogger("ralphman.watch-dispatcher")


class DeliveryMixin:
    """Notification delivery and per-chat serialization.

    The drain of the per-chat pending queues lives in
    :class:`~ralphman.watch_dispatcher.delivery_drain.DrainMixin`
    (composed alongside this mixin by ``WatchDispatcher``); the
    delivery replay lives in
    :mod:`~ralphman.watch_dispatcher.replay`.
    """

    # -- delivery (per-chat serialization) -------------------------------------

    def _deliver(self, sub: dict, target: dict) -> None:
        """Deliver one fired subscription's notification to its chat.

        The notification is the real ``tool``-role result appended
        against the parked turn's original watch call_id, followed by
        a resume turn request. When the chat has a turn in flight the
        result is queued and delivered when the turn completes
        (``TurnBusyError`` becomes a queue).
        """
        try:
            self.chat_store.get_chat(sub["chat_id"])
        except Exception:  # noqa: BLE001 - the chat is gone
            self._log_drop(sub, "chat deleted before delivery")
            return
        # Chat-level stop: while the chat's stop flag is set
        # the fired subscription is NOT delivered — no resume turn is
        # started. The subscription stays ``fired`` and the sweep's
        # delivery replay (:meth:`_deliver_fired`) re-delivers it once
        # the user clears the flag (a user message or cancel-watch):
        # no state is lost, the loop simply waits for the user.
        if self.turn_manager.is_stop_set(sub["chat_id"]):
            self._log_drop(sub, "chat stopped by user before delivery")
            return
        # Per-chat serialization: when a turn is in flight the
        # notification waits in the per-chat pending queue and is
        # delivered when the turn completes (``TurnBusyError`` becomes
        # a queue instead of a rejection). The tool result is appended
        # at delivery time, so the result and its resume turn stay in
        # order even when several notifications queue up.
        if self.turn_manager.is_running(sub["chat_id"]):
            self._enqueue(sub["chat_id"], sub, target)
            return
        self._start_delivery(sub, target)

    def _can_start(self, chat_id: str) -> bool:
        """True when a turn may be started for ``chat_id`` right now.

        A chat whose notifications are being drained is off-limits:
        the drain runs on the completing worker thread, and starting a
        turn from that thread would deadlock (the worker would wait
        for its own join).
        """
        if self.turn_manager.is_running(chat_id):
            return False
        # The drain runs on the completing worker thread: even though
        # the turn has ended, ``is_running`` may still report it (the
        # manager keeps the finished turn until the next start). The
        # worker thread object is the authoritative liveness signal:
        # while it is alive, starting a new turn for the chat would
        # race the worker's own completion handling.
        if self._worker_alive(chat_id):
            return False
        return True

    def _worker_alive(self, chat_id: str) -> bool:
        """True while the chat's last worker thread is still exiting.

        ``TurnManager`` keeps the finished turn in ``_turns`` until the
        next start, so ``is_running`` can report a turn that has
        already ended. The worker thread object is the authoritative
        liveness signal: while it is alive, starting a new turn for the
        chat would deadlock (the new worker's ``thread.start()`` joins
        the dying worker).
        """
        turn = self.turn_manager.get_turn(chat_id)
        thread = getattr(turn, "thread", None) if turn is not None else None
        return thread is not None and thread.is_alive()

    def _start_delivery(self, sub: dict, target: dict) -> None:
        """Append the real tool result and start the resume turn.

        The result is appended first: the resume turn runs from the
        persisted history, so the result must be stored before the
        engine reads it. A :class:`TurnBusyError` from the start (a
        turn slipped in between the check and the start) degrades to a
        queue: the result is removed again so it is re-appended at the
        queued delivery (the result must never be stored twice).
        """
        self._append_notification(sub, target)
        if not self._can_start(sub["chat_id"]):
            # A turn slipped in between the check and the start (or a
            # drain is in progress): degrade to a queue. The result is
            # removed again so it is re-appended at the queued
            # delivery (the result must never be stored twice).
            self._remove_notification(sub)
            self._enqueue(sub["chat_id"], sub, target)
            return
        # The completion hook is registered *before* the start: the
        # hook delivers any notifications queued during the turn (in
        # order) when the turn ends, and registering after the start
        # would race the worker's completion.
        self._register_completion(sub["chat_id"])
        try:
            self.turn_manager.start_turn(
                sub["chat_id"], self._resume_worker(sub["chat_id"]))
        except turn_manager_module.TurnBusyError:
            self._remove_notification(sub)
            self._enqueue(sub["chat_id"], sub, target)
            return
        # The delivery is recorded only on the success path: the
        # degrade paths above remove the result again (it is
        # re-appended at the queued delivery), so the marker must not
        # be set there. A crash between the append and this write is
        # covered by the replay's call_id scan (see the replay
        # module).
        self._mark_delivered(sub)
        # Success only: the degrade paths above leave the notification
        # pending, so the banner must stay there.
        self._emit_resumed(sub, target)

    def _emit_resumed(self, sub: dict, target: dict) -> None:
        """Publish ``watch_resumed`` on the chat's channel (best-effort).

        The banner is a hint in BOTH directions (``watch_parked``
        shows, ``watch_resumed`` hides); a missed event either way is
        an accepted gap — the open/reconnect refetch reconciles. A
        failed publish must never break the delivery.
        """
        payload = {"chatId": sub["chat_id"], "until": sub["condition"]}
        # ``name`` is not stored; mirror watch_parked's (name/target/
        # until) shape. Target: goal watches use the card row (``id``),
        # feature watches carry it under ``feature_id``.
        if sub.get("target_kind") == "goal":
            payload["name"] = "goal_watch"
        elif sub.get("target_kind"):
            payload["name"] = "feature_watch"
        if target:
            target_id = target.get("id") or target.get("feature_id")
            if target_id:
                payload["target"] = target_id
        try:
            self.emit_fn(sub["chat_id"], "watch_resumed", payload)
        except Exception:  # noqa: BLE001 - the banner is a hint
            logger.debug("watch_resumed publish failed for chat %s",
                         sub["chat_id"], exc_info=True)

    def _mark_delivered(self, sub: dict) -> None:
        """Record the delivery: set ``delivered_at`` on the row.

        Best-effort: a failed write leaves the marker NULL and the
        replay's call_id scan still recognises the delivery (the
        result is already in the chat), so the failure is logged and
        swallowed — the delivery itself succeeded.
        """
        try:
            with self.store._board() as conn:  # noqa: SLF001 - store seam
                conn.execute(
                    "UPDATE watch_subscriptions SET delivered_at = ? "
                    "WHERE id = ?", (time.time(), sub["id"]))
        except Exception:  # noqa: BLE001 - the scan covers the gap
            logger.debug("watch dispatcher: could not record delivery "
                         "for subscription #%s", sub["id"],
                         exc_info=True)

    def _remove_notification(self, sub: dict) -> None:
        """Remove the tool result appended by a failed delivery.

        The result is the chat's last message (a ``tool`` result whose
        ``tool_call_id`` matches a watch call in the preceding
        assistant message); removing it keeps the stored history
        consistent when the delivery degrades to a queue (the result
        is re-appended at delivery). No ``message`` event is published
        here: the append already published one, and the rollback
        un-appends — a second event would render a phantom message;
        the queued re-delivery publishes its own event at drain time.
        """
        try:
            messages = self.chat_store.list_messages(sub["chat_id"])
        except Exception:  # noqa: BLE001 - best-effort cleanup
            return
        if not messages:
            return
        last = messages[-1]
        if last.get("role") != "tool":
            return
        try:
            with self.chat_store._catalogue() as conn:  # noqa: SLF001
                conn.execute(
                    "DELETE FROM messages WHERE chat_id = ? AND seq = ?",
                    (sub["chat_id"], last["seq"]))
        except Exception:  # noqa: BLE001 - best-effort cleanup
            pass

    def _resume_worker(self, chat_id: str):
        """The ``run(turn)`` body of a notification resume turn.

        The turn itself is the resume entry point
        (:func:`chat_api.resume_chat_turn`): the engine runs from the
        persisted history (the appended tool result is already stored),
        no user text is involved.
        """
        def run(turn):
            try:
                self._resume(chat_id)
                turn.state = "completed"
            except Exception as exc:  # noqa: BLE001 - reported via state
                turn.error = str(exc) or exc.__class__.__name__
                turn.state = "error"
        return run

    def _resume(self, chat_id: str) -> None:
        """Run the resume entry point (injectable seam)."""
        if self._resume_fn is not None:
            self._resume_fn(chat_id)
            return
        try:
            import chat_api
            chat_api.resume_chat_turn(chat_id)
        except ImportError:
            pass  # no chat engine in this process; the pair is stored

    def _register_completion(self, chat_id: str) -> None:
        """Register the turn-completion hook for one chat (once per chat).

        When the chat's turn ends, any notifications queued for the
        chat during the turn are delivered in order. The hook is
        registered before the turn starts (the turn object does not
        exist yet at registration time), so it can never miss the
        worker's completion.
        """
        with self._lock:
            if chat_id in self._hooked:
                return
            self._hooked.add(chat_id)

        def on_complete(completed_chat_id, _turn):
            with self._lock:
                self._hooked.discard(completed_chat_id)
            # The drain runs on this worker's thread: until the worker
            # exits, no turn may be started for the chat (the new
            # worker's start would join the dying worker). The flag is
            # set *before* the drain so a drain that cannot start a
            # turn hands the queue to a wait-drain thread instead of
            # giving up.
            with self._lock:
                self._drain_wait.add(completed_chat_id)
            try:
                self._drain(completed_chat_id)
            finally:
                pass

        try:
            self.turn_manager.on_complete(chat_id, on_complete)
        except Exception:  # noqa: BLE001 - the hook is best-effort
            with self._lock:
                self._hooked.discard(chat_id)

    def _enqueue(self, chat_id: str, sub: dict, target: dict) -> None:
        """Queue one notification for delivery after the chat's turn.

        The completion hook is registered here too — not only at
        delivery start: the in-flight turn that caused the queueing
        may have started before any dispatcher delivery (e.g. a user
        message turn), so without a hook registered *now* the queue
        would never drain when that turn ends.
        """
        with self._lock:
            self._pending.setdefault(chat_id, []).append((sub, target))
        self._register_completion(chat_id)

    # -- the notification tool result -------------------------------------------

    @staticmethod
    def _fmt_ts(value) -> str:
        """Format a stored unix timestamp as UTC text ("" when absent).

        Delegates to :func:`~ralphman.watch_dispatcher.message_text.fmt_ts`
        (the formatting lives in its own cohesive module).
        """
        return message_text.fmt_ts(value)

    def _append_notification(self, sub: dict, target: dict) -> None:
        """Append the real tool result against the original watch call.

        Watch parking: the parked turn left the watch call dangling in the
        chat's history (the assistant message carrying the call, no
        result). Delivery appends the ``tool``-role result against the
        subscription's stored ``call_id`` — the watch call that created
        it — so a batch that parked several watch calls answers each
        fired subscription against its own call
        (:meth:`_find_dangling_call_id`; legacy NULL-call_id rows fall
        back to the dangling scan). No synthetic assistant copy, no
        fresh call_id. When no call_id can be resolved (legacy row,
        unexpected history shape — e.g. the call was already answered),
        the result is appended as a standalone tool message so the
        notification is never silently lost.
        """
        result = self._format_result(sub, target)
        call_id = self._find_dangling_call_id(sub["chat_id"], sub)
        message = self.chat_store.add_message(
            sub["chat_id"], "tool", result, tool_call_id=call_id)
        # The append is client-visible: publish the same ``message``
        # event the turn engine emits for its own appends so an open
        # chat view renders the result live — the parked chat is idle,
        # so the client's turn-running reconcile never covers it.
        # Best-effort: a failed publish never breaks the delivery
        # (the open/reconnect refetch remains the fallback).
        self._emit_message(sub["chat_id"], message)

    def _emit_message(self, chat_id: str, message: dict) -> None:
        """Publish the stored message as a ``message`` event (best-effort).

        Same payload shape as the turn engine's ``_add``
        (``dict(message, chatId=chat_id)``): the client's message
        handler appends the event to the selected chat's thread
        without a refetch. A failed publish is logged and swallowed —
        the delivery already persisted the message.
        """
        try:
            self.emit_fn(chat_id, "message", dict(message, chatId=chat_id))
        except Exception:  # noqa: BLE001 - the refetch is the fallback
            logger.debug("message publish failed for chat %s", chat_id,
                         exc_info=True)

    def _find_dangling_call_id(self, chat_id: str, sub: dict) -> str | None:
        """The call_id the notification result must be appended against.

        The subscription row's stored ``call_id`` (the watch call that
        created it) is authoritative: a batch may park N watch calls
        in one turn, and each fired subscription delivers its result
        against its OWN call — never an arbitrary dangling call.

        Legacy rows carry ``NULL`` in ``call_id`` (registered before
        the column was recorded): they fall back to the dangling scan
        — the first dangling parkable call in the history — keeping
        their old behavior. Returns ``None`` when the row has no
        call_id and no dangling parkable call is found (the caller
        appends a standalone result).
        """
        stored = sub.get("call_id")
        if stored:
            return str(stored)
        try:
            messages = self.chat_store.list_messages(chat_id)
        except Exception:  # noqa: BLE001 - degrade to a standalone result
            return None
        dangling = dangling_parkable_calls(messages)
        if not dangling:
            return None
        return dangling[0].get("id")

    def _format_result(self, sub: dict, target: dict) -> str:
        """The bounded notification result (outcome + waited + history).

        The text shaping lives in
        :mod:`~ralphman.watch_dispatcher.message_text`; this is the
        mixin's store-bound entry point, supplying the fire moment
        (the subscription's ``fired_at``, stamped by ``_fire``) and
        the best-effort fetches the formatter needs (history, the
        goal-iteration count, the feature's cards).
        """
        return message_text.format_result(
            sub, target, self._safe_history,
            fire_ts=sub.get("fired_at"),
            safe_iterations=self._safe_iterations,
            safe_feature_cards=self._safe_feature_cards)

    @staticmethod
    def _append_time_line(lines: list, label: str, value) -> None:
        """Append a ``label: time`` line when the timestamp is present."""
        message_text.append_time_line(lines, label, value)

    def _safe_history(self, kind: str, target_id: str) -> list:
        """The last :data:`HISTORY_ROWS` history rows (best-effort)."""
        return message_text.safe_history(self.store, kind, target_id)

    def _safe_iterations(self, card_id: str):
        """The goal's iteration count (best-effort; ``None`` unknown)."""
        return message_text.safe_goal_iterations(self.store, card_id)

    def _safe_feature_cards(self, feature_id: str) -> list:
        """The feature's cards (best-effort; ``[]`` when unreadable)."""
        return message_text.safe_feature_cards(self.store, feature_id)

    def _log_drop(self, sub: dict, reason: str) -> None:
        """Log a dropped notification (chat deleted) silently."""
        print("watch dispatcher: subscription #%s dropped (%s)"
              % (sub["id"], reason), file=sys.stderr, flush=True)
