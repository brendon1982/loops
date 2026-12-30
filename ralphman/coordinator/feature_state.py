#!/usr/bin/env python3
"""Feature-state mixin for the :class:`Coordinator`.

The feature-state half of the coordinator: the scheduler hooks
(``on_card_done`` rollup detection, ``on_card_failed`` flagging),
the attention-flag refresh, the scheduler eligibility/ordering
hooks, the feature status transitions, and the startup remap of
features stranded in the retired ``reviewing`` / ``attention``
statuses.
The class-level state (``_lock``, ``_stop_event``,
``_cancel_event``, ``_thread``) is owned by ``Coordinator`` in
:mod:`ralphman.coordinator.core`; this mixin only reads/writes it
through ``self``.
"""

from __future__ import annotations

import logging

try:
    from ralphman import events_log
except ImportError:  # running with ralphman/ itself on sys.path (server)
    import events_log

from .publish import (
    publish_feature_moved,
    publish_feature_transition,
    publish_feature_updated,
)

logger = logging.getLogger("ralphman.coordinator")


class FeatureStateMixin:
    """Feature lifecycle methods mixed into :class:`Coordinator`."""

    # -- crash recovery -------------------------------------------------------

    def recover(self) -> list[dict]:
        """Remap features stranded in retired statuses at startup.

        ``reviewing`` is a retired status: no code path produces it
        any more, but existing databases may hold features stranded
        mid-pipeline by an earlier server version. Each such feature
        is remapped once at startup: ``complete`` when every one of
        its cards is ``done``, ``running`` otherwise (work remains).

        ``attention`` is likewise retired (feature attention is the
        ``needs_attention`` flag now): a stranded ``attention`` row
        is remapped unconditionally to ``running`` — the settled
        decision needs no rollup check. (The schema migration
        already remaps such rows; this is the second safety net.)

        The startup cursor hygiene runs too
        (:meth:`events_log.EventLog.reset_lagging_cursors`): a
        consumer cursor behind the pruned window is reset per the
        documented rule, so a restart never strands a consumer.

        Returns the list of remapped ``(feature_id, status)`` pairs.
        """
        self._reset_lagging_cursors()
        remapped = []
        for feature in self.store.list_features():
            status = feature["status"]
            if status == "attention":
                # Unconditional remap: attention is flag-only now, the
                # work presumably remains.
                remapped.append(self._remap_status(feature["id"], "running"))
                continue
            if status != "reviewing":
                continue
            rollup = self.store.feature_rollup(feature["id"])
            target = ("complete"
                      if rollup["total"] > 0
                      and rollup["done"] == rollup["total"]
                      else "running")
            remapped.append(self._remap_status(feature["id"], target))
        return remapped

    def _remap_status(self, feature_id: str, status: str) -> dict:
        """Write a stranded-row remap and publish the transition."""
        self.store.rewrite_feature_status(feature_id, status)
        # The remap is a coordinator-driven status change: the
        # startup clients must learn about it from the permanent
        # board stream like every other transition.
        publish_feature_moved(self.store, feature_id)
        publish_feature_transition(feature_id)
        return {"featureId": feature_id, "status": status}

    def _reset_lagging_cursors(self) -> None:
        """Startup cursor hygiene: reset lagging cursors.

        Best-effort: a failure here must never block the rest of the
        recovery (the per-read clamp in ``read_events`` is the
        backstop anyway).
        """
        try:
            events_log.reset_lagging_cursors()
        except Exception:  # noqa: BLE001 - hygiene is best-effort
            # Best-effort stays, but log at debug so the
            # skipped hygiene pass is findable.
            logger.debug("coordinator: lagging-cursor reset failed",
                         exc_info=True)

    # -- scheduler hooks (cheap; called inline on the scheduler thread) --------

    def on_card_done(self, card: dict) -> None:
        """Rollup detection after a goal card reached ``done``.

        When the card's feature is ``running`` and every one of its
        cards is ``done``, the feature moves straight to
        ``complete`` (no review pipeline exists any more).
        """
        feature_id = card["feature_id"]
        try:
            feature = self.store.get_feature(feature_id)
        except Exception:  # noqa: BLE001 - the feature may be gone
            # Defensive: every card carries a feature_id, but the
            # feature row itself can be deleted (the sanctioned
            # done-card exception keeps done cards after a feature
            # deletion). The swallow stays, but log with the feature
            # id so a real store failure is diagnosable.
            logger.warning("coordinator: on_card_done could not load "
                           "feature %s", feature_id, exc_info=True)
            return
        if feature["status"] != "running":
            return
        rollup = self.store.feature_rollup(feature_id)
        total = rollup["total"]
        if total > 0 and rollup["done"] == total:
            self.set_feature_status(feature_id, "complete")

    def on_card_failed(self, card: dict) -> None:
        """Post-failure hook (the halt flag is already set atomically).

        The scheduler sets the feature's ``needs_attention`` flag in
        the same transaction as the move to ``failed`` (the atomic
        failure lifecycle), so this hook has no write left to make.
        It stays a diagnostic probe: a vanished feature row is
        logged with the feature id (the same contract as
        :meth:`on_card_done` — defensive, since every card carries a
        ``feature_id`` but a feature row can be deleted), because a
        failed attention flag is exactly what needs to be visible
        after the fact.

        The feature stays in its current status (``running`` — the
        goal loop's ``wip`` column is the card's, not the feature's);
        the ``needs_attention`` flag blocks the whole queue until the
        user resolves the failed card (the flag then clears
        automatically — see :meth:`refresh_attention`).
        """
        feature_id = card["feature_id"]
        try:
            self.store.get_feature(feature_id)
        except Exception:  # noqa: BLE001 - the feature may be gone
            # Defensive: every card carries a feature_id, but the
            # feature row itself can be deleted. The swallow stays,
            # but log with the feature id so a real store failure is
            # diagnosable.
            logger.warning("coordinator: on_card_failed could not load "
                           "feature %s", feature_id, exc_info=True)

    def refresh_attention(self) -> None:
        """Clear ``needs_attention`` when no ``failed`` cards remain.

        Settled rule: the flag clears automatically once the user has
        resolved every failed card of the feature (moved or re-run);
        no manual flag-clearing action is required.

        The clear goes through :meth:`set_feature_attention`, so the
        flag write and its ``attention_cleared`` history row are one
        transaction; features without the flag are skipped (the loop
        only iterates flagged features, but the store method is a
        no-op for an already-cleared flag anyway).
        """
        for feature in self.store.list_features():
            if not feature["needs_attention"]:
                continue
            failed = sum(
                1 for card in self.store.cards_for_feature(feature["id"])
                if card["column"] == "failed")
            if failed == 0:
                self.store.set_feature_attention(feature["id"], False)

    # -- eligibility (installed on the scheduler) -----------------------------

    def card_eligible(self, card: dict, snapshot: dict = None) -> bool:
        """The scheduler eligibility hook (settled rules, see docstring).

        Every card carries a ``feature_id`` (the store requires a
        feature parent), so eligibility is always evaluated against
        the card's feature. While any feature has the
        ``needs_attention`` flag set (a failed goal; the flag clears
        automatically once no ``failed`` cards remain, and the halt
        lifts with it) the whole queue is blocked: no card is
        eligible. A card is also ineligible while its feature
        has a ``depends_on`` feature-link whose predecessor feature is
        not ``complete`` (the feature-level dependency gate: the code
        dependency that today is held manually by keeping the feature
        in draft/backlog; the goals become schedulable once the
        predecessor completes). Otherwise a card is eligible when its
        feature is ``running``; the scheduler's FIFO-by-position pick
        then prefers the lowest-position feature's goals (feature
        position is the primary ordering key the wiring layer
        applies).

        ``snapshot`` is the scheduler's consistent pick snapshot (see
        :meth:`~ralphman.board.BoardStore.todo_pick_snapshot`): when
        given, the halt state and the card's feature status are read
        from it instead of fresh per-card queries, so the whole pick
        observes one instant. Without it the rules are evaluated
        against the store directly (standalone use).
        """
        feature_id = card["feature_id"]
        if snapshot is not None:
            if snapshot.get("queue_blocked"):
                return False
            if card.get("feature_needs_attention"):
                return False
            if card.get("feature_blocked"):
                return False
            return card.get("feature_status") == "running"
        for feature in self.store.list_features():
            # Archived features never halt the queue: nothing runs
            # on them, so a stale attention flag on one is inert
            # (mirrors the pick snapshot's queue_blocked rule).
            if feature["status"] == "archived":
                continue
            if feature["needs_attention"]:
                return False
        try:
            feature = self.store.get_feature(feature_id)
        except Exception:  # noqa: BLE001 - a vanished feature blocks
            return False
        if feature["status"] != "running":
            return False
        # The feature-level dependency gate: blocked_by lists the
        # depends_on predecessors that are not complete (see
        # BoardStore.blocked_features).
        for blocked in self.store.blocked_features():
            if blocked["id"] == feature_id:
                return False
        return True

    def queue_blocked(self, snapshot: dict) -> bool:
        """The scheduler's global-halt gate (whole-queue block).

        True when any feature has the ``needs_attention`` flag set —
        the same rule
        :meth:`card_eligible` applies per card, read from the
        scheduler's consistent pick snapshot so the halt state and
        the pick observe one instant.
        """
        return bool(snapshot.get("queue_blocked"))

    def feature_order_key(self, card: dict, snapshot: dict = None):
        """The scheduler's ordering key for one eligible card.

        ``(feature_position, card_position, card_id)`` — goals of
        older features (lower feature position) are worked through
        before newer features' goals. Every card carries a
        ``feature_id`` (the store requires a feature parent), so the
        key is always feature-position-led.

        ``snapshot`` is the scheduler's consistent pick snapshot (see
        :meth:`~ralphman.board.BoardStore.todo_pick_snapshot`): when
        given, the feature position is read from the card's snapshot
        row instead of a fresh per-card query, so the whole pick
        observes one instant. Without it the key is evaluated against
        the store directly (standalone use).
        """
        feature_id = card["feature_id"]
        if snapshot is not None:
            position = card.get("feature_position")
            if position is None:
                # A vanished feature sorts last (same rule as the
                # store-read path below).
                position = float("inf")
            return (position, card["position"], card["id"])
        try:
            position = self.store.get_feature(feature_id)["position"]
        except Exception:  # noqa: BLE001 - treat a vanished feature as last
            position = float("inf")
        return (position, card["position"], card["id"])

    # -- feature status transitions -------------------------------------------

    def set_feature_status(self, feature_id: str, status: str) -> dict:
        """Move a feature to ``status`` (history recorded by the store).

        A plain status move: completing a feature has no pipeline
        precondition any more.

        After the write, the transition is published (board-channel
        ``feature_moved`` plus the internal ``feature.transition``
        topic) so a fresh board client and the watch machinery learn
        about the change without an incidental event arriving first.
        A no-op move (same status) publishes nothing.
        """
        feature = self.store.get_feature(feature_id)
        updated = self.store.update_feature(feature_id, status=status)
        if updated["status"] != feature["status"]:
            publish_feature_moved(self.store, feature_id)
            publish_feature_transition(feature_id)
        return updated

    def start_feature(self, feature_id: str) -> dict:
        """``draft → running``: the user (or the first goal) starts it.

        A feature already ``running`` is returned unchanged; any other
        non-terminal status is left alone (the transition rules are
        the coordinator's, not a blanket setter).
        """
        feature = self.store.get_feature(feature_id)
        if feature["status"] == "draft":
            return self.set_feature_status(feature_id, "running")
        return feature

    # -- attention notes --------------------------------------------------------

    def _note_attention(self, feature_id: str, note: str) -> None:
        """Append an explanatory note to the feature's description.

        The features table has no notes column; the description is the
        user-visible place for the explanatory note (the status
        transition itself is already in the feature history).
        """
        try:
            feature = self.store.get_feature(feature_id)
        except Exception:  # noqa: BLE001 - the feature may be gone
            # The swallow stays, but log with the feature id.
            logger.warning("coordinator: attention note could not load "
                           "feature %s", feature_id, exc_info=True)
            return
        description = feature["description"] or ""
        marker = "[attention]"
        if marker in description:
            return
        note_line = "%s %s" % (marker, note)
        updated = ("%s\n\n%s" % (description, note_line)).strip()
        self.store.update_feature(feature_id, description=updated)
        # A text-only edit: ``feature_updated`` (not ``feature_moved``)
        # matches the API layer's convention for description edits, so
        # the board view re-renders the amended description. The
        # transition topic also fires: the note is the attention
        # lifecycle's observable marker, and the watch machinery's
        # feature subscriptions should re-evaluate on it.
        publish_feature_updated(self.store, feature_id)
        publish_feature_transition(feature_id)
