#!/usr/bin/env python3
"""Delivery-replay mixin: the recorded-delivery check for fired rows.

:class:`ReplayMixin` owns the replay half of the watch dispatcher:
which ``fired`` subscriptions still need their notification result
delivered, and how that verdict is reached.

The verdict is a record, not a snapshot. A subscription carries two
delivery columns (board migration 16):

* ``delivered_at`` — the recorded delivery marker, set when the
  notification result has been appended to the chat. Set → delivered;
  the chat is never consulted.
* ``call_id`` — the id of the watch tool call that created the
  subscription (dispatch context captured at registration). When the
  marker is not yet set, the **whole** chat message array is scanned
  for a ``tool``-role result answering that call — position-
  independent, so later messages never change the verdict. This also
  covers the crash window between appending the result and recording
  the marker.
* Legacy rows carry ``NULL`` in both columns: the call is inferred
  from the subscription's ``target_id`` (a watch tool call in the
  chat's assistant messages whose arguments reference the target),
  and the same whole-array scan decides.

The old chat-tail heuristic (the chat's *last* message being the
result) was a snapshot: any later message flipped the verdict back to
"not delivered", and a replayed result (appended with no dangling
watch call to attach to) could never satisfy the check — an infinite
delivery loop fed by its own deliveries.
"""

from __future__ import annotations

import json

from ._common import watch_support

try:
    from ralphman.chat_engine.context import WATCH_TOOL_NAMES
except ImportError:  # running with ralphman/ itself on sys.path (server)
    from chat_engine.context import WATCH_TOOL_NAMES


class ReplayMixin:
    """The fired-subscription replay and its delivery verdict."""

    def _deliver_fired(self) -> int:
        """Deliver every ``fired`` subscription whose result is missing.

        The replay path: a subscription marked ``fired`` by a
        process that died before the tool result reached the chat
        store is delivered exactly once by the restarted process. The
        verdict is the recorded delivery (``delivered_at``) or, while
        the marker is not yet set, a whole-array scan of the chat for
        the result answering the subscription's watch call (see
        :meth:`_delivered`). Returns the number of deliveries
        performed.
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
            # Chat-level stop: a stopped chat's fired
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
                    "status, created, fired_at, call_id, delivered_at "
                    "FROM watch_subscriptions "
                    "WHERE status = ? ORDER BY id",
                    (watch_support.STATUS_FIRED,)).fetchall()
            return [dict(row) for row in rows]
        except Exception:  # noqa: BLE001 - an empty replay is not fatal
            return []

    def _delivered(self, sub: dict) -> bool:
        """True when the subscription's tool result is in the chat.

        Three steps, in order (see the module docstring):

        1. ``delivered_at`` set → delivered; the chat is not read.
        2. ``call_id`` set → the whole message array is scanned for a
           ``tool``-role result whose ``tool_call_id`` equals it.
        3. ``call_id`` NULL (legacy rows) → the watch call is inferred
           from ``target_id`` (a watch tool call in the chat's
           assistant messages whose arguments reference the target),
           and the same whole-array scan decides.

        The scan is position-independent: later messages in the chat
        never change the verdict.
        """
        if sub.get("delivered_at") is not None:
            return True
        call_id = sub.get("call_id")
        if not call_id:
            call_id = self._infer_watch_call_id(sub)
        if not call_id:
            return False
        try:
            messages = self.chat_store.list_messages(sub["chat_id"])
        except Exception:  # noqa: BLE001 - an unreadable chat replays
            return False
        wanted = str(call_id)
        for message in messages:
            if message.get("role") != "tool":
                continue
            tool_call_id = message.get("tool_call_id")
            if tool_call_id is not None and str(tool_call_id) == wanted:
                return True
        return False

    def _infer_watch_call_id(self, sub: dict):
        """The call_id of a watch call referencing ``sub``'s target.

        Legacy fallback for rows registered before ``call_id`` was
        recorded: find a watch tool call in the chat's assistant
        messages whose arguments reference the subscription's
        ``target_id``. Returns ``None`` when no such call exists (the
        caller treats the subscription as not delivered).
        """
        try:
            messages = self.chat_store.list_messages(sub["chat_id"])
        except Exception:  # noqa: BLE001 - an unreadable chat replays
            return None
        target_id = str(sub.get("target_id") or "")
        for message in messages:
            if message.get("role") != "assistant":
                continue
            for call in message.get("tool_calls") or []:
                name = (call.get("function") or {}).get("name", "")
                if name not in WATCH_TOOL_NAMES:
                    continue
                if not self._call_references_target(call, target_id):
                    continue
                call_id = call.get("id")
                if call_id:
                    return call_id
        return None

    @staticmethod
    def _call_references_target(call: dict, target_id: str) -> bool:
        """Whether a watch tool call's arguments reference ``target_id``.

        The arguments are JSON text; a corrupt value simply does not
        reference the target (the inference is best-effort).
        """
        if not target_id:
            return False
        raw = (call.get("function") or {}).get("arguments") or "{}"
        try:
            arguments = json.loads(raw)
        except (ValueError, TypeError):
            return False
        if not isinstance(arguments, dict):
            return False
        return any(str(value) == target_id for value in arguments.values())
