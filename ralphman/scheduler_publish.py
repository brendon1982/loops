#!/usr/bin/env python3
"""Board-channel publish helper for the scheduler (goal 82 split).

Extracted from :mod:`scheduler` so the module stays under the 500-line
limit (AGENTS.md). ``scheduler`` re-exports :func:`publish_card_moved`,
so ``from scheduler import publish_card_moved`` keeps working.
"""

from __future__ import annotations

try:
    import events_log
except ImportError:  # running with ralphman/ itself on sys.path (server)
    events_log = None


def publish_card_moved(store, card_id: str) -> None:
    """Publish ``card_moved`` on the board channel for one lifecycle move.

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
        events_log.publish(events_log.BOARD_CHANNEL, "card_moved",
                           {"card": card, "type": "card_moved"})
    except Exception:  # noqa: BLE001 - publishing is best-effort
        # Goal 77: best-effort stays, but log so a failed publish is
        # findable. The logger lives in ``scheduler`` (same subsystem).
        from scheduler import logger
        logger.warning("card_moved publish failed for card %s",
                       card_id, exc_info=True)
