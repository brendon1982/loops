#!/usr/bin/env python3
"""Board-channel publish helper for the scheduler (goal 82 split).

Extracted from :mod:`scheduler` so the module stays under the 500-line
limit (AGENTS.md). ``scheduler`` re-exports :func:`publish_card_moved`,
so ``from scheduler import publish_card_moved`` keeps working.
"""

from __future__ import annotations

try:
    import events_log
    from events_log import contract
except ImportError:  # running with ralphman/ itself on sys.path (server)
    events_log = None  # type: ignore[assignment]
    contract = None  # type: ignore[assignment]


def publish_card_moved(store, card_id: str) -> None:
    """Publish the lifecycle-move events for one scheduler move.

    Two publishes per lifecycle move, both best-effort:

    * ``card_moved`` on the board channel (client UI), and
    * ``goal.transition`` on the durable topic (goal 83) so the watch
      dispatcher's fast hook path evaluates the card immediately,
      without waiting for the coordinator's sweep backstop.

    Every scheduler lifecycle move goes through this helper so no call
    site can forget the publish. The payload shape matches the API
    layer's ``card_moved`` event (``board_api/cards.py``: ``{"card": ...}``
    with the full card record), so the existing client handler works
    unchanged.

    Goal 82: the payload also carries ``"type": "card_moved"`` — the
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
        # Goal 91: the payload shape comes from the contract module.
        events_log.publish(events_log.BOARD_CHANNEL, "card_moved",
                           contract.make_card_moved(card))
    except Exception:  # noqa: BLE001 - publishing is best-effort
        # Goal 77: best-effort stays, but log so a failed publish is
        # findable. The logger lives in ``scheduler`` (same subsystem).
        from scheduler import logger
        logger.warning("card_moved publish failed for card %s",
                       card_id, exc_info=True)
    _publish_goal_transition(card_id)


def _publish_goal_transition(card_id: str) -> None:
    """Publish the durable ``goal.transition`` topic for one card.

    Mirrors ``board_api._common._publish_goal_transition``: best-effort,
    logged at debug (goal 77). The watch dispatcher's sweep backstop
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
        from scheduler import logger
        logger.debug("goal transition publish failed for card %s",
                     card_id, exc_info=True)
