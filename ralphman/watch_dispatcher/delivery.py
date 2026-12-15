#!/usr/bin/env python3
"""Delivery mixin: per-chat serialization of watch notifications.

:class:`DeliveryMixin` turns a fired subscription into a notification
message pair (an assistant message carrying a copy of the watch tool
call with a fresh call_id, then the ``tool``-role result) appended to
the target chat, followed by a resume turn request. When the chat has
a turn in flight the pair waits in a per-chat pending queue and is
delivered when the turn completes (``TurnBusyError`` becomes a queue
instead of a rejection). The delivery replay lives in the sibling
:mod:`~ralphman.watch_dispatcher.replay` module.
"""

from __future__ import annotations

import sys
import threading
import time

from shared.clock import RealClock

from ._common import HISTORY_ROWS, turn_manager_module

#: The statuses a feature moves out of ``running`` for (the
#: ``left_running`` terminal-ish set; mirrors the dispatcher's
#: predicate). A fire with a status outside this set plus the
#: needs-attention flag was triggered by the flag.
_TERMINALISH_STATUSES = ("complete", "attention", "draft", "reviewing")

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
            import logging
            logging.getLogger("ralphman.watch-dispatcher").debug(
                "watch dispatcher: could not record delivery for "
                "subscription #%s", sub["id"], exc_info=True)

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
                # Chat-level stop: the user stopped the chat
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
            deadline = self.clock.now() + 5.0
            while self.clock.now() < deadline:
                if not self._worker_alive(chat_id):
                    break
                self.clock.sleep(0.01)
            with self._lock:
                self._drain_wait.discard(chat_id)
            # The worker has exited (or the wait timed out): the queue
            # can be delivered now.
            self._drain(chat_id)

        threading.Thread(target=wait_and_drain,
                         name="ralphman-watch-drain-%s" % chat_id,
                         daemon=True).start()

    # -- the notification tool result -------------------------------------------

    @staticmethod
    def _fmt_ts(value) -> str:
        """Format a stored unix timestamp as UTC text ("" when absent).

        Mirrors ``tools/feature_tools._fmt_time``: the dependency
        direction forbids ``ralphman`` importing the chat-tools tree,
        so the formatter is duplicated here rather than shared.
        """
        if value is None:
            return ""
        try:
            return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(float(value)))
        except (ValueError, OSError):
            return str(value)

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
        registered = self._fmt_ts(sub.get("created"))
        if sub["target_kind"] == "goal":
            lines.append("Watch fired: goal %s reached '%s'."
                         % (sub["target_id"], target["column"]))
            lines.append("Goal: %s" % target["title"])
            lines.append("Column: %s" % target["column"])
            if target.get("exit_status"):
                lines.append("Exit status: %s" % target["exit_status"])
            if target.get("error"):
                lines.append("Error: %s" % target["error"])
            self._append_time_line(lines, "Started", target.get("started_at"))
            self._append_time_line(lines, "Finished", target.get("finished_at"))
            self._append_time_line(lines, "Updated", target.get("updated"))
            history = self._safe_history("card", sub["target_id"])
        else:
            lines.append("Watch fired: feature %s status is '%s'."
                         % (sub["target_id"], target["status"]))
            lines.append("Feature: %s" % target["title"])
            lines.append("Status: %s" % target["status"])
            if target.get("needs_attention"):
                lines.append("Needs attention: yes")
                if target["status"] not in _TERMINALISH_STATUSES:
                    lines.append(
                        "Trigger: a goal of this feature failed "
                        "(needs-attention flag set) while the "
                        "feature is still '%s'." % target["status"])
            self._append_time_line(lines, "Created", target.get("created"))
            self._append_time_line(lines, "Updated", target.get("updated"))
            history = self._safe_history("feature", sub["target_id"])
        self._append_time_line(lines, "Watch registered",
                               sub.get("created"), utc=True)
        if history:
            lines.append("")
            lines.append("Recent history (UTC):")
            for row in history:
                at = self._fmt_ts(row.get("created"))
                suffix = " at=%s" % at if at else ""
                lines.append("- %s -> %s (%s)%s"
                             % (row.get("from_column") or "-",
                                row.get("to_column") or "-",
                                row.get("reason") or "-",
                                suffix))
        return "\n".join(lines)

    @staticmethod
    def _append_time_line(lines: list, label: str, value,
                          utc: bool = False) -> None:
        """Append a ``label: time`` line when the timestamp is present.

        Every timestamp in the result is UTC: ``utc=True`` labels the
        line itself, the history section header labels its rows.
        """
        text = DeliveryMixin._fmt_ts(value)
        if not text:
            return
        suffix = " (UTC)" if utc else ""
        lines.append("%s: %s%s" % (label, text, suffix))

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

    def _log_drop(self, sub: dict, reason: str) -> None:
        """Log a dropped notification (chat deleted) silently."""
        print("watch dispatcher: subscription #%s dropped (%s)"
              % (sub["id"], reason), file=sys.stderr, flush=True)