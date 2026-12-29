#!/usr/bin/env python3
"""Board-channel publish helper for the scheduler.

Extracted from the package facade to keep the file under the 500-line
limit (AGENTS.md). The facade re-exports :func:`publish_card_moved`,
so ``from scheduler import publish_card_moved`` keeps working.
"""

from __future__ import annotations

import logging

try:
    import events_log
    from events_log import contract
except ImportError:  # running with ralphman/ itself on sys.path (server)
    events_log = None  # type: ignore[assignment]
    contract = None  # type: ignore[assignment]

logger = logging.getLogger("ralphman.scheduler")


def publish_card_moved(store, card_id: str) -> None:
    """Publish the lifecycle-move events for one scheduler move.

    Two publishes per lifecycle move, both best-effort:

    * ``card_moved`` on the board channel (client UI), and
    * ``goal.transition`` on the durable topic so the watch
      dispatcher's fast hook path evaluates the card immediately,
      without waiting for the coordinator's sweep backstop.

    Every scheduler lifecycle move goes through this helper so no call
    site can forget the publish. The payload shape matches the API
    layer's ``card_moved`` event (``board_api/cards.py``: ``{"card": ...}``
    with the full card record), so the existing client handler works
    unchanged.

    The payload also carries ``"type": "card_moved"`` — the
    durable event log stores only ``(channel, payload)``, and the watch
    dispatcher matches board-channel events on ``payload["type"]``.

    Best-effort (same discipline as ``board_api._common``'s publish
    helpers): a publish failure is swallowed so it can never kill the
    scheduler loop.
    """
    if events_log is None:
        return
    try:
        card = store.get_card(card_id)
        # The payload shape comes from the contract module.
        events_log.publish(events_log.BOARD_CHANNEL, "card_moved",
                           contract.make_card_moved(card))
    except Exception:  # noqa: BLE001 - publishing is best-effort
        # Best-effort stays, but log so a failed publish is
        # findable. The logger lives in the package facade (same
        # subsystem).
        import scheduler
        logger = scheduler.logger
        logger.warning("card_moved publish failed for card %s",
                       card_id, exc_info=True)
    _publish_goal_transition(card_id)


def publish_scheduler_status(scheduler) -> None:
    """Publish a ``scheduler_status`` board event for loop lifecycle.

    Published when a goal loop starts (card picked todo->wip) or
    finishes (done / stopped / failed), so a browser sitting on the
    board reconciles its ``#system-status`` header immediately instead
    of keeping stale text until a page revisit. Mirrors
    ``scheduler_service``'s loop-publish payload shape (the same fields
    ``GET /api/scheduler/status`` reports, minus the scans) so the
    client's ``applySystemStatus`` handles it unchanged:
    ``running`` and ``currentCardId`` from the scheduler itself, and
    ``halted``/``coordinator`` best-effort (degrade to ``None`` /
    ``{"running": False}`` — the same degradation the status endpoint
    applies, so a status failure can never kill the scheduler loop).

    Best-effort (same discipline as :func:`publish_card_moved`): a
    publish failure is swallowed and logged, never fatal.
    """
    if events_log is None:
        return
    try:
        import paths
        try:
            halted = _halted_payload(scheduler.store)
        except Exception:  # noqa: BLE001 - status must stay readable
            halted = None
        try:
            coordinator = paths.coordinator
            coordinator_payload = {"running": coordinator.is_running} \
                if coordinator is not None else {"running": False}
        except Exception:  # noqa: BLE001 - status must stay readable
            coordinator_payload = {"running": False}
        payload = {
            "running": scheduler.is_running,
            "currentCardId": scheduler.current_card_id,
            "halted": halted,
            "coordinator": coordinator_payload,
            "type": "scheduler_status",
        }
        events_log.publish(events_log.BOARD_CHANNEL, "scheduler_status",
                           payload)
    except Exception:  # noqa: BLE001 - publishing is best-effort
        logger.warning("scheduler_status publish failed", exc_info=True)


def _halted_payload(store) -> dict | None:
    """Name the feature halting the queue, or ``None`` when nothing is.

    The halt condition mirrors the scheduler's eligibility gate (any
    live feature in ``attention`` status or flagged
    ``needs_attention`` halts the queue); the lowest-position flagged
    feature names the halt deterministically. Same rule as the status
    API's halt payload, duplicated because the scheduler package
    cannot import ``scheduler_service`` (layering).
    """
    try:
        features = store.list_features()
    except Exception:  # noqa: BLE001 - status must stay readable
        return None
    flagged = [f for f in features
               if f["status"] != "archived"
               and (f["status"] == "attention" or f["needs_attention"])]
    if not flagged:
        return None
    blocker = min(flagged, key=lambda f: (f["position"], f["id"]))
    return {"featureId": blocker["id"], "featureTitle": blocker["title"]}


def _publish_goal_transition(card_id: str) -> None:
    """Publish the durable ``goal.transition`` topic for one card.

    Mirrors ``board_api._common._publish_goal_transition``: best-effort,
    logged at debug. The watch dispatcher's sweep backstop
    re-evaluates pending subscriptions periodically, so a failed publish
    never loses a notification — the hook path is just faster.
    """
    if events_log is None:
        return
    try:
        events_log.publish_transition(
            events_log.GOAL_TRANSITION_TOPIC,
            contract.make_goal_transition(card_id))
    except Exception:  # noqa: BLE001 - publishing is best-effort
        import scheduler
        logger = scheduler.logger
        logger.debug("goal transition publish failed for card %s",
                     card_id, exc_info=True)
