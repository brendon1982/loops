#!/usr/bin/env python3
"""Iteration-event mixin: firing ``iteration_completed`` subscriptions.

:class:`IterationEvaluationMixin` handles the durable
``goal.iteration`` rows (one loop iteration finished). Unlike the
state conditions, ``iteration_completed`` is an **edge condition**:
the pending ``status`` is the only check — there is no state
predicate to re-evaluate — so the fire goes straight through the
idempotent ``_fire`` conditional UPDATE and the event payload carries
everything the delivery notification renders.

One event fires two evaluations:

* the goal-kind subscriptions for the event's card; and
* the feature-kind subscriptions for the card's parent feature (the
  id is re-read from the board store — the authoritative-state rule).

A missing parent feature is not an error (a card may have none): the
goal-kind fire already ran, and there is no feature to evaluate.
"""

from __future__ import annotations

import logging

from ._common import watch_support

from .evaluation import ITERATION_COMPLETED

logger = logging.getLogger("ralphman.watch-dispatcher")


class IterationEvaluationMixin:
    """The ``goal.iteration`` consumer: goal + parent-feature fires."""

    def evaluate_iteration(self, card_id: str, event: dict) -> int:
        """Fire the pending ``iteration_completed`` rows for one iteration.

        ``event`` carries the iteration context the delivery renders
        (``iteration``, ``status``, ``steps``); it is stamped on the
        subscription dict the fire returns so the delivery path can
        read it. Returns the number of subscriptions fired.

        The goal-kind rows fire for the event's card; the feature-kind
        rows for the card's parent feature (id re-read from the board
        store — authoritative state, never the payload). A vanished
        goal expires its pending rows (lazy expiry); a card with no
        feature simply has no feature-kind fire.
        """
        fired = 0
        card = self._card(card_id)
        for sub in self._pending_for("goal", card_id):
            if sub["condition"] != ITERATION_COMPLETED:
                continue
            if card is None:
                # Lazy expiry: the watched goal was deleted.
                self._expire(sub["id"])
                continue
            if self._fire(sub):
                self._deliver_iteration(sub, card, event)
                fired += 1
        feature_id = (card or {}).get("feature_id")
        if feature_id:
            feature = self._feature(feature_id)
            for sub in self._pending_for("feature", feature_id):
                if sub["condition"] != ITERATION_COMPLETED:
                    continue
                if feature is None:
                    # Lazy expiry: the parent feature was deleted.
                    self._expire(sub["id"])
                    continue
                if self._fire(sub):
                    self._deliver_iteration(sub, feature, event)
                    fired += 1
        return fired

    def _deliver_iteration(self, sub: dict, target, event: dict) -> None:
        """Deliver one fired ``iteration_completed`` notification.

        The event payload IS the authoritative record of the iteration
        that ended (the card's column cannot express it), so the
        iteration lines render from the stamped event dict; ``target``
        (the freshly re-read card/feature record) only supplies the
        identity lines (title/status) and the timestamps.
        """
        sub["iteration_event"] = dict(event)
        try:
            self._deliver(sub, target)
        except Exception:  # noqa: BLE001 - the fire is already durable
            logger.debug("watch dispatcher: iteration_completed delivery "
                         "for subscription #%s failed", sub["id"],
                         exc_info=True)
