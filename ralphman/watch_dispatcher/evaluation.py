#!/usr/bin/env python3
"""Evaluation mixin: authoritative-state condition checks and firing.

:class:`EvaluationMixin` re-reads the current state from the DB (the
card's column, the feature's status) before firing a pending
subscription — never trusting the event payload alone (the goal's
authoritative-state rule). Firing is idempotent: one conditional
UPDATE per subscription. Also holds the housekeeping sweep backstop,
the subscription queries and the authoritative-state reads.
"""

from __future__ import annotations

import time

from ._common import watch_support


#: The edge condition fired by the durable iteration-finished event
#: (``goal.iteration``). The string is spelled here (not imported from
#: ``tools.feature_board.watch_support``) so the dispatcher package stays importable
#: under both import styles; the vocabulary pin test keeps the two in
#: sync.
ITERATION_COMPLETED = "iteration_completed"


class EvaluationMixin:
    """Condition evaluation, the idempotent fire, and the sweep backstop."""

    # -- evaluation (authoritative state, idempotent fire) --------------------

    def evaluate_goal(self, card_id: str) -> int:
        """Evaluate the pending goal subscriptions for one card.

        Re-reads the card's column from the DB (never trusts the event
        payload), fires every pending subscription whose condition is
        satisfied, and expires the pending ones when the card is gone.
        Returns the number of subscriptions fired.
        """
        fired = 0
        for sub in self._pending_for("goal", card_id):
            card = self._card(card_id)
            if card is None:
                # Lazy expiry: the watched goal was deleted.
                self._expire(sub["id"])
                continue
            if not self._goal_satisfied(sub["condition"], card["column"]):
                continue
            if self._fire(sub):
                fired += 1
                self._deliver(sub, card)
        return fired

    def evaluate_feature(self, feature_id: str) -> int:
        """Evaluate the pending feature subscriptions for one feature.

        Same authoritative-state rule as :meth:`evaluate_goal`: the
        feature's status is re-read from the DB before firing.
        """
        fired = 0
        for sub in self._pending_for("feature", feature_id):
            feature = self._feature(feature_id)
            if feature is None:
                self._expire(sub["id"])
                continue
            if not self._feature_satisfied(sub["condition"], feature):
                continue
            if self._fire(sub):
                fired += 1
                self._deliver(sub, feature)
        return fired

    def _goal_satisfied(self, condition: str, column: str) -> bool:
        """The goal condition vocabulary (tools.feature_board.watch_support)."""
        if condition == ITERATION_COMPLETED:
            # Edge condition: only the event path fires it, never a
            # state predicate — the explicit False guards against the
            # 'any' fallthrough below silently firing the wrong
            # condition on a misrouted call.
            return False
        if condition == "done":
            return column == "done"
        if condition == "failed":
            return column == "failed"
        # 'any': the goal leaves 'wip' (reaches done or failed).
        return column in ("done", "failed")

    def _feature_satisfied(self, condition: str, feature: dict) -> bool:
        """The feature condition vocabulary (tools.feature_board.watch_support).

        A goal failure sets the feature's ``needs_attention`` flag
        atomically with the card move but leaves ``status`` 'running',
        so the attention-ish conditions fire on the flag (read from
        the freshly re-read feature row, never the event payload) —
        the ``attention`` status itself is retired. A flagged feature
        is NOT complete: 'complete' stays a pure status condition.
        """
        if condition == ITERATION_COMPLETED:
            # Edge condition: only the event path fires it, never a
            # state predicate (the explicit False guards the fallthrough
            # below — see ``_goal_satisfied``).
            return False
        status = feature["status"]
        flagged = bool(feature.get("needs_attention"))
        if condition == "complete":
            return status == "complete"
        if condition == "attention":
            # Flag-only: the 'attention' status is retired; a goal
            # failure fires the watch via the flag.
            return flagged
        # 'left_running': any terminal-ish move out of 'running'
        # (complete, draft, or archived — archiving is a move out of
        # 'running' like any other), or the attention flag set (a
        # failed goal under a running feature). Mirrors
        # ``message_text.TERMINALISH_STATUSES``.
        return (status in ("complete", "draft", "archived")
                or flagged)

    # -- the fire (idempotent) ------------------------------------------------

    def _fire(self, sub: dict) -> bool:
        """Mark one pending subscription ``fired``; True when it fired.

        One conditional UPDATE (``WHERE status = 'pending'``): a
        duplicate event for an already-fired subscription fires
        nothing (the goal's idempotency rule). The fire moment is
        also stamped on the in-memory ``sub`` dict (the DB row's
        ``fired_at`` alone would not reach the delivery path, which
        renders the ``Waited:`` line from this dict).
        """
        now = time.time()
        try:
            with self.store._board() as conn:  # noqa: SLF001 - store seam
                cur = conn.execute(
                    "UPDATE watch_subscriptions SET status = ?, "
                    "fired_at = ? WHERE id = ? AND status = ?",
                    (watch_support.STATUS_FIRED, now, sub["id"],
                     watch_support.STATUS_PENDING))
                if cur.rowcount != 1:
                    return False
        except Exception:  # noqa: BLE001 - a broken fire is not fatal
            return False
        sub["fired_at"] = now
        return True

    def _expire(self, sub_id: int) -> None:
        """Mark one pending subscription ``expired`` (best-effort)."""
        try:
            with self.store._board() as conn:  # noqa: SLF001 - store seam
                conn.execute(
                    "UPDATE watch_subscriptions SET status = ? "
                    "WHERE id = ? AND status = ?",
                    (watch_support.STATUS_EXPIRED, sub_id,
                     watch_support.STATUS_PENDING))
        except Exception:  # noqa: BLE001 - expiry is best-effort
            pass

    def _cancel(self, sub_id: int) -> None:
        """Mark one pending subscription ``cancelled`` (best-effort)."""
        try:
            with self.store._board() as conn:  # noqa: SLF001 - store seam
                conn.execute(
                    "UPDATE watch_subscriptions SET status = ? "
                    "WHERE id = ? AND status = ?",
                    (watch_support.STATUS_CANCELLED, sub_id,
                     watch_support.STATUS_PENDING))
        except Exception:  # noqa: BLE001 - cancellation is best-effort
            pass

    def _chat_exists(self, chat_id: str) -> bool:
        """Whether the chat still exists (the sweep's orphan predicate).

        Only a *confirmed* :class:`ChatNotFoundError` counts as gone:
        any other failure (a broken catalogue read) counts as alive so
        a transient error never cancels a live subscription.
        """
        try:
            from chats import ChatNotFoundError
        except ImportError:  # running with ralphman/ itself on sys.path
            import sys as _sys
            import os as _os
            _sys.path.insert(0, _os.path.dirname(_os.path.dirname(
                _os.path.abspath(__file__))))
            from chats import ChatNotFoundError
        try:
            self.chat_store.get_chat(chat_id)
            return True
        except ChatNotFoundError:
            return False
        except Exception:  # noqa: BLE001 - a broken read is not "gone"
            return True


    # -- the sweep backstop ------------------------------------------------------

    def sweep(self) -> int:
        """Re-evaluate every pending subscription (housekeeping backstop).

        The coordinator's housekeeping thread calls this periodically,
        so transitions that bypassed the hooks (manual DB moves,
        direct store writes) still fire. The sweep is a backstop, not
        the primary mechanism — the hook path is. Returns the number
        of subscriptions fired.
        """
        fired = 0
        for sub in self._pending_subscriptions():
            # Lazy backstop: a pending subscription whose
            # chat no longer exists is cancelled here — the eager path
            # (delete_chat) normally cancels first, but orphans created
            # by paths that bypass it (direct DB writes, a crash between
            # the two stores) would otherwise sit pending forever and
            # fire into a deleted chat. Only a *confirmed* missing chat
            # cancels: a broken read must not cancel a live subscription.
            if not self._chat_exists(sub["chat_id"]):
                self._cancel(sub["id"])
                continue
            if self.turn_manager.is_stop_set(sub["chat_id"]):
                # Chat-level stop: the user stopped the chat;
                # its pending subscriptions are not evaluated (a fired
                # condition would otherwise deliver a resume turn the
                # user just stopped). They stay pending and are
                # re-evaluated on a later sweep once the flag is cleared.
                continue
            if sub["condition"] == ITERATION_COMPLETED:
                # Edge condition, no state predicate: the sweep
                # re-evaluates by re-reading columns, which can never
                # satisfy this condition — the event path is the only
                # fire source, so pending rows are skipped here.
                continue
            if sub["target_kind"] == "goal":
                fired += self.evaluate_goal(sub["target_id"])
            else:
                fired += self.evaluate_feature(sub["target_id"])
        # Delivery replay: a subscription fired by a process
        # that died before the tool result was stored is
        # delivered exactly once here (the recorded delivery marker,
        # with a whole-array call_id scan as the fallback).
        fired += self._deliver_fired()
        return fired

    # -- subscription queries ----------------------------------------------------

    def _pending_subscriptions(self) -> list:
        """Every pending subscription row, oldest first."""
        try:
            with self.store._board() as conn:  # noqa: SLF001 - store seam
                rows = conn.execute(
                    "SELECT id, chat_id, target_kind, target_id, condition, "
                    "status, created, fired_at, call_id "
                    "FROM watch_subscriptions "
                    "WHERE status = ? ORDER BY id",
                    (watch_support.STATUS_PENDING,)).fetchall()
            return [dict(row) for row in rows]
        except Exception:  # noqa: BLE001 - an empty sweep is not fatal
            return []

    def _pending_for(self, target_kind: str, target_id: str) -> list:
        """The pending subscriptions for one target, oldest first."""
        try:
            with self.store._board() as conn:  # noqa: SLF001 - store seam
                rows = conn.execute(
                    "SELECT id, chat_id, target_kind, target_id, condition, "
                    "status, created, fired_at, call_id "
                    "FROM watch_subscriptions "
                    "WHERE target_kind = ? AND target_id = ? "
                    "AND status = ? ORDER BY id",
                    (target_kind, target_id,
                     watch_support.STATUS_PENDING)).fetchall()
            return [dict(row) for row in rows]
        except Exception:  # noqa: BLE001 - an empty result is not fatal
            return []

    # -- authoritative-state reads ------------------------------------------------

    def _card(self, card_id: str):
        try:
            return self.store.get_card(card_id)
        except Exception:  # noqa: BLE001 - a vanished card counts as gone
            return None

    def _feature(self, feature_id: str):
        try:
            return self.store.get_feature(feature_id)
        except Exception:  # noqa: BLE001 - a vanished feature counts as gone
            return None
