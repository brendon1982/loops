#!/usr/bin/env python3
"""Feature-state mixin for the :class:`Coordinator`.

The feature-state half of the coordinator: the scheduler hooks
(``on_card_done`` rollup detection, ``on_card_failed`` flagging),
the attention-flag refresh, the scheduler eligibility/ordering
hooks, the feature status transitions (with the completion
guard), and the crash recovery of stale ``reviewing`` features.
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

from .constants import RECOVERY_ERROR
from .publishing import publish_interrupted, publish_reviewable

logger = logging.getLogger("ralphman.coordinator")


class FeatureStateMixin:
    """Feature lifecycle methods mixed into :class:`Coordinator`."""

    # -- crash recovery -------------------------------------------------------

    def recover(self) -> list[dict]:
        """Fail stale pipeline runs of ``reviewing`` features (startup).

        A feature left in ``reviewing`` at startup means its pipeline
        run died with the previous server process. Every in-flight
        (``running``) run of such a feature is marked ``failed`` with
        the recovery outcome, and the feature is flagged
        ``attention`` with an explanatory note. The partial pipeline
        is never auto-re-run — the user decides.

        Additions around the existing behaviour:

        * every stale run also publishes a durable
          ``pipeline.interrupted`` event (the feature channel plus the
          board channel), so the UI/agent can see what happened and a
          re-run is one action away;
        * the startup cursor hygiene runs first
          (:meth:`events_log.EventLog.reset_lagging_cursors`): a
          consumer cursor behind the pruned window is reset per the
          documented rule, so a restart never strands a consumer.

        Returns the list of recovered feature ids.
        """
        self._reset_lagging_cursors()
        recovered = []
        for feature in self.store.features_by_status().get("reviewing", []):
            feature_id = feature["id"]
            runs = self.store.list_pipeline_runs(feature_id)
            stale = [run for run in runs if run["status"] == "running"]
            for run in stale:
                self.store.finish_pipeline_run(
                    run["id"], "failed", outcome=RECOVERY_ERROR)
                publish_interrupted(feature_id, run)
            self.store.update_feature(feature_id, needs_attention=1)
            self._note_attention(feature_id, RECOVERY_ERROR)
            recovered.append(feature_id)
        return recovered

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
        cards is ``done``, the feature moves to ``reviewing`` and a
        ``feature.reviewable`` event is published on the durable queue.
        The pipeline run itself happens on the dedicated
        pipeline-consumer thread — this hook returns immediately and
        the scheduler thread never runs a pipeline.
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
            self.set_feature_status(feature_id, "reviewing")
            publish_reviewable(feature_id, card)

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
        no manual flag-clearing action is required. A feature whose
        status is ``attention`` keeps the flag until the user moves
        it back (the status transition is the user's decision).

        This path never completes a feature. A feature whose
        latest pipeline run is ``failed`` or ``stopped`` keeps its
        ``needs_attention`` flag even when no goal card is ``failed``
        (the pipeline failure is the unresolved problem), and a
        feature whose latest run is still ``running`` is left alone.
        """
        for feature in self.store.list_features():
            if not feature["needs_attention"]:
                continue
            if feature["status"] == "attention":
                continue
            run = self._latest_run(feature["id"])
            if run is not None and run["status"] in ("failed", "stopped",
                                                     "running"):
                continue
            failed = sum(
                1 for card in self.store.cards_for_feature(feature["id"])
                if card["column"] == "failed")
            if failed == 0:
                self.store.update_feature(feature["id"], needs_attention=0)

    # -- eligibility (installed on the scheduler) -----------------------------

    def card_eligible(self, card: dict, snapshot: dict = None) -> bool:
        """The scheduler eligibility hook (settled rules, see docstring).

        Every card carries a ``feature_id`` (the store requires a
        feature parent), so eligibility is always evaluated against
        the card's feature. While any feature is in ``attention`` or
        ``reviewing`` — or has the ``needs_attention`` flag set (a
        failed goal; the flag clears automatically once no ``failed``
        cards remain, and the halt lifts with it) — the whole queue is
        blocked: no card is eligible. Otherwise a card is eligible
        when its feature is ``running``; the scheduler's FIFO-by-
        position pick then prefers the lowest-position feature's goals
        (feature position is the primary ordering key the wiring layer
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
            return card.get("feature_status") == "running"
        for feature in self.store.list_features():
            if feature["status"] in ("attention", "reviewing"):
                return False
            if feature["needs_attention"]:
                return False
        try:
            feature = self.store.get_feature(feature_id)
        except Exception:  # noqa: BLE001 - a vanished feature blocks
            return False
        return feature["status"] == "running"

    def queue_blocked(self, snapshot: dict) -> bool:
        """The scheduler's global-halt gate (whole-queue block).

        True when any feature is in ``attention``/``reviewing`` or has
        the ``needs_attention`` flag set — the same rule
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

        Completion guard: a feature may only move to
        ``complete`` when its latest pipeline run finished with status
        ``complete``. A latest run that is ``failed``, ``stopped`` or
        still ``running`` blocks the transition (ValueError) — a
        failed pipeline must never be papered over by a completion.
        """
        if status == "complete":
            run = self._latest_run(feature_id)
            if run is not None and run["status"] in ("failed", "stopped",
                                                     "running"):
                raise ValueError(
                    "Refusing to complete feature %s: its latest pipeline "
                    "run is %s." % (feature_id, run["status"]))
        return self.store.update_feature(feature_id, status=status)

    def _latest_run(self, feature_id: str) -> dict | None:
        """The feature's most recent pipeline run row, or None."""
        runs = self.store.list_pipeline_runs(feature_id)
        return runs[-1] if runs else None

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

    def _flag_failed_run(self, feature_id: str, run_status: str,
                         note: str) -> None:
        """Send the feature to ``attention`` after a failed/stopped run.

        When a pipeline run fails (or the user stops it), the
        feature goes to ``attention`` with ``needs_attention=1`` and an
        explanatory note (the existing ``_note_attention`` machinery).
        The feature is never completed on this path.
        """
        self.store.update_feature(feature_id, status="attention",
                                  needs_attention=1)
        self._note_attention(
            feature_id,
            "Pipeline run %s: %s" % (run_status, note))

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