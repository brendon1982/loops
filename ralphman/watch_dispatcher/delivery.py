#!/usr/bin/env python3
"""Delivery mixin: per-chat serialization of watch notifications.

:class:`DeliveryMixin` turns a fired subscription into a notification
message pair (an assistant message carrying a copy of the watch tool
call with a fresh call_id, then the ``tool``-role result) appended to
the target chat, followed by a resume turn request. When the chat has
a turn in flight the pair waits in a per-chat pending queue and is
delivered when the turn completes (``TurnBusyError`` becomes a queue
instead of a rejection). Also holds the delivery replay
(:meth:`DeliveryMixin._deliver_fired`).
"""

from __future__ import annotations

import sys
import threading
import time

from ._common import HISTORY_ROWS, turn_manager_module, watch_support

try:
    from ralphman.chat_engine.context import _dangling_watch_calls
except ImportError:  # running with ralphman/ itself on sys.path (server)
    from chat_engine.context import _dangling_watch_calls


class DeliveryMixin:
    """Notification delivery, per-chat serialization, and replay."""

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
        # Chat-level stop (goal 19): while the chat's stop flag is set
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

    def _remove_notification(self, sub: dict) -> None:
        """Remove the tool result appended by a failed delivery.

        The result is the chat's last message (a ``tool`` result whose
        ``tool_call_id`` matches a watch call in the preceding
        assistant message); removing it keeps the stored history
        consistent when the delivery degrades to a queue (the result
        is re-appended at delivery).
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

    def _drain(self, chat_id: str) -> None:
        """Deliver every queued notification for one chat, in order.

        Runs on the completing worker thread (the ``on_complete``
        hook): while the drain is in progress the chat is marked as
        draining so no resume turn is started from this thread (that
        would deadlock the worker on its own join). Queued
        notifications that cannot be delivered now are re-queued and
        left for the next completion hook.

        When the drain cannot start a turn (the completing worker has
        not exited yet), the queue is handed to a short-lived drain
        thread that waits for the worker to exit and then delivers —
        the drain must not simply give up, or the queue would only
        drain on the *next* completion hook (which may never come).
        """
        with self._lock:
            self._draining[chat_id] = threading.get_ident()
        try:
            while True:
                with self._lock:
                    queue = self._pending.get(chat_id) or []
                    if not queue:
                        self._pending.pop(chat_id, None)
                        return
                    sub, target = queue.pop(0)
                try:
                    self.chat_store.get_chat(sub["chat_id"])
                except Exception:  # noqa: BLE001 - the chat is gone
                    self._log_drop(sub, "chat deleted before delivery")
                    continue
                # Chat-level stop (goal 19): the user stopped the chat
                # while notifications were queued — drop the queue.
                # The subscriptions stay ``fired``; the sweep's replay
                # re-delivers them once the flag is cleared.
                if self.turn_manager.is_stop_set(chat_id):
                    self._log_drop(sub, "chat stopped by user before delivery")
                    continue
                if not self._can_start(chat_id):
                    # A new turn started between the drain and the
                    # start (or the completing worker has not exited
                    # yet): re-queue at the front and stop draining.
                    with self._lock:
                        self._pending.setdefault(chat_id, []).insert(
                            0, (sub, target))
                        waiting = chat_id in self._drain_wait
                    if waiting:
                        # The completing worker is still exiting on
                        # this thread: hand the queue to a drain thread
                        # that waits for the worker to exit, then
                        # delivers (the queue must not wait for a
                        # completion hook that may never come).
                        self._spawn_wait_drain(chat_id)
                    return
                self._start_delivery(sub, target)
                # After a delivery the worker may still be exiting
                # (the drain runs on its thread): keep looping only
                # while a turn can actually be started.
                if not self._can_start(chat_id):
                    continue
        finally:
            with self._lock:
                self._draining.pop(chat_id, None)

    def _spawn_wait_drain(self, chat_id: str) -> None:
        """Start a thread that drains ``chat_id`` once its worker exits.

        Used when the drain ran on the completing worker's own thread:
        the worker has not exited yet, so starting a turn now would
        deadlock (the new worker's ``thread.start()`` joins the dying
        worker). The drain thread waits for the worker to exit and then
        drains the queue.
        """
        def wait_and_drain():
            # Wait for the completing worker thread to exit — the
            # authoritative liveness signal. The ``_drain_wait`` flag
            # is only a marker that a wait-drain is pending; it is
            # cleared here once the worker is gone (the worker itself
            # never clears it: it is still inside the completion hook
            # while the drain runs).
            deadline = time.time() + 5.0
            while time.time() < deadline:
                if not self._worker_alive(chat_id):
                    break
                time.sleep(0.01)
            with self._lock:
                self._drain_wait.discard(chat_id)
            # The worker has exited (or the wait timed out): the queue
            # can be delivered now.
            self._drain(chat_id)

        threading.Thread(target=wait_and_drain,
                         name="ralphman-watch-drain-%s" % chat_id,
                         daemon=True).start()

    # -- the notification tool result -------------------------------------------

    def _append_notification(self, sub: dict, target: dict) -> None:
        """Append the real tool result against the original watch call.

        Watch parking: the parked turn left the watch call dangling in the
        chat's history (the assistant message carrying the call, no
        result). Delivery finds that dangling call and appends the
        ``tool``-role result against its **original call_id** — no
        synthetic assistant copy, no fresh call_id. When no dangling
        call matches (the history shape is unexpected — e.g. the call
        was already answered), the result is appended as a standalone
        tool message so the notification is never silently lost.
        """
        result = self._format_result(sub, target)
        call_id = self._find_dangling_call_id(sub["chat_id"])
        self.chat_store.add_message(sub["chat_id"], "tool", result,
                                    tool_call_id=call_id)

    def _find_dangling_call_id(self, chat_id: str) -> str | None:
        """The original call_id of the chat's dangling watch call.

        The parked turn's watch call is the delivery target: the
        result must be appended against the same call_id the model
        issued. Returns ``None`` when no dangling watch call is found
        (the caller appends a standalone result).
        """
        try:
            messages = self.chat_store.list_messages(chat_id)
        except Exception:  # noqa: BLE001 - degrade to a standalone result
            return None
        dangling = _dangling_watch_calls(messages)
        if not dangling:
            return None
        return dangling[0].get("id")

    def _format_result(self, sub: dict, target: dict) -> str:
        """The bounded notification result (final record + history rows).

        Mirrors the old ``goal_watch`` output shape: the final record
        (the goal card / the feature) plus the last few history rows.
        """
        lines = []
        if sub["target_kind"] == "goal":
            lines.append("Watch fired: goal %s reached '%s'."
                         % (sub["target_id"], target["column"]))
            lines.append("Goal: %s" % target["title"])
            lines.append("Column: %s" % target["column"])
            if target.get("exit_status"):
                lines.append("Exit status: %s" % target["exit_status"])
            if target.get("error"):
                lines.append("Error: %s" % target["error"])
            history = self._safe_history("card", sub["target_id"])
        else:
            lines.append("Watch fired: feature %s status is '%s'."
                         % (sub["target_id"], target["status"]))
            lines.append("Feature: %s" % target["title"])
            lines.append("Status: %s" % target["status"])
            if target.get("needs_attention"):
                lines.append("Needs attention: yes")
            history = self._safe_history("feature", sub["target_id"])
        if history:
            lines.append("")
            lines.append("Recent history:")
            for row in history:
                lines.append("- %s -> %s (%s)"
                             % (row.get("from_column") or "-",
                                row.get("to_column") or "-",
                                row.get("reason") or "-"))
        return "\n".join(lines)

    def _safe_history(self, kind: str, target_id: str) -> list:
        """The last :data:`HISTORY_ROWS` history rows (best-effort)."""
        try:
            if kind == "card":
                rows = self.store.card_history(target_id)
            else:
                rows = self.store.feature_history(target_id)
        except Exception:  # noqa: BLE001 - history is decoration
            return []
        return rows[-HISTORY_ROWS:]

    def _deliver_fired(self) -> int:
        """Deliver every ``fired`` subscription whose result is missing.

        The replay path: a subscription marked ``fired`` by a
        process that died before the tool result reached the chat
        store is delivered exactly once by the restarted process. The
        delivery marker is the appended result itself (the chat's last
        message is a tool result answering a watch call): a chat whose
        tail already carries the result is considered delivered;
        otherwise the result is (re-)appended and the resume turn
        requested. Returns the number of deliveries performed.
        """
        delivered = 0
        for sub in self._fired_subscriptions():
            if self._delivered(sub):
                continue
            try:
                self.chat_store.get_chat(sub["chat_id"])
            except Exception:  # noqa: BLE001 - the chat is gone
                self._log_drop(sub, "chat deleted before delivery")
                continue
            # Chat-level stop (goal 19): a stopped chat's fired
            # subscriptions wait here until the user clears the flag
            # (the replay runs on every sweep, so delivery resumes
            # automatically once the flag is gone).
            if self.turn_manager.is_stop_set(sub["chat_id"]):
                continue
            target = (self._card(sub["target_id"]) if sub["target_kind"] == "goal"
                      else self._feature(sub["target_id"]))
            if target is None:
                continue  # the target vanished: nothing to deliver
            self._start_delivery(sub, target)
            delivered += 1
        return delivered

    def _fired_subscriptions(self) -> list:
        """Every ``fired`` subscription row, oldest first."""
        try:
            with self.store._board() as conn:  # noqa: SLF001 - store seam
                rows = conn.execute(
                    "SELECT id, chat_id, target_kind, target_id, condition, "
                    "status, created, fired_at FROM watch_subscriptions "
                    "WHERE status = ? ORDER BY id",
                    (watch_support.STATUS_FIRED,)).fetchall()
            return [dict(row) for row in rows]
        except Exception:  # noqa: BLE001 - an empty replay is not fatal
            return []

    def _delivered(self, sub: dict) -> bool:
        """True when the subscription's tool result is in the chat.

        Watch-parking shape: the chat's last message is a ``tool`` result
        whose ``tool_call_id`` matches a watch tool call in the
        preceding assistant message (the parked turn's original call).
        A chat whose tail is not such a result has not received this
        notification (the result was lost with the process that fired
        the subscription).
        """
        try:
            messages = self.chat_store.list_messages(sub["chat_id"])
        except Exception:  # noqa: BLE001 - an unreadable chat replays
            return False
        if len(messages) < 2:
            return False
        last, second_last = messages[-1], messages[-2]
        if (last.get("role") == "tool"
                and second_last.get("role") == "assistant"
                and second_last.get("tool_calls")):
            call_id = last.get("tool_call_id")
            if not call_id:
                return False
            for call in second_last["tool_calls"]:
                if str(call.get("id")) != str(call_id):
                    continue
                name = (call.get("function") or {}).get("name", "")
                if name in ("goal_watch", "feature_watch"):
                    return True
        return False

    def _log_drop(self, sub: dict, reason: str) -> None:
        """Log a dropped notification (chat deleted) silently."""
        print("watch dispatcher: subscription #%s dropped (%s)"
              % (sub["id"], reason), file=sys.stderr, flush=True)