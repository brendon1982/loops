#!/usr/bin/env python3
"""Board-channel publish helpers for the coordinator.

Coordinator-driven feature status changes (the ``on_card_done``
rollup, ``start_feature``, the attention note) publish the same
events as the API layer's status-change path, so a fresh board
client learns about them from the permanent board SSE stream —
no incidental event has to arrive first.

The publish is deliberately NOT inside
:meth:`~ralphman.board.BoardStore.update_feature`: the store
publishes only creation events, API-layer callers already publish
their own, and a store-level publish would double-publish every
API-driven change. Instead the coordinator centralizes the publish
here and calls it from its transition methods.

Mirrors ``scheduler_publish`` for the scheduler side: every
coordinator transition goes through one helper so no call site can
forget the publish.
"""

from __future__ import annotations

import logging

try:
    from ralphman import events_log
    from events_log import contract
except ImportError:  # running with ralphman/ itself on sys.path (server)
    events_log = None  # type: ignore[assignment]
    contract = None  # type: ignore[assignment]

logger = logging.getLogger("ralphman.coordinator")


def publish_feature_moved(store, feature_id: str) -> None:
    """Publish ``feature_moved`` on the board channel (best-effort).

    Payload shape comes from the contract module
    (``{"type": "feature_moved", "feature": <record>}``), matching the
    API layer's status-change publish. A publish failure is logged
    (warning — a silent board event is a real visibility loss) and
    never affects the status change itself.
    """
    if events_log is None:
        return
    try:
        feature = store.get_feature(feature_id)
        events_log.publish(events_log.BOARD_CHANNEL, "feature_moved",
                           contract.make_feature_event("feature_moved",
                                                       feature))
    except Exception:  # noqa: BLE001 - publishing is best-effort
        logger.warning("feature_moved publish failed for feature %s",
                       feature_id, exc_info=True)


def publish_feature_updated(store, feature_id: str) -> None:
    """Publish ``feature_updated`` on the board channel (best-effort).

    The text-edit counterpart of :func:`publish_feature_moved`, with
    the same API-layer convention: text-only changes (the attention
    note) are updates, not movements.
    """
    if events_log is None:
        return
    try:
        feature = store.get_feature(feature_id)
        events_log.publish(events_log.BOARD_CHANNEL, "feature_updated",
                           contract.make_feature_event("feature_updated",
                                                       feature))
    except Exception:  # noqa: BLE001 - publishing is best-effort
        logger.warning("feature_updated publish failed for feature %s",
                       feature_id, exc_info=True)


def publish_feature_transition(feature_id: str) -> None:
    """Publish the durable ``feature.transition`` topic (best-effort).

    The watch machinery's fast hook path for feature state changes.
    Best-effort at debug level (same contract as
    ``board_api._common._publish_feature_transition``): the watch
    dispatcher's sweep backstop re-evaluates pending subscriptions
    periodically, so a failed publish never loses a notification —
    the hook path is just faster.
    """
    if events_log is None:
        return
    try:
        events_log.publish_transition(
            events_log.FEATURE_TRANSITION_TOPIC,
            contract.make_feature_transition(feature_id))
    except Exception:  # noqa: BLE001 - publishing is best-effort
        logger.debug("feature transition publish failed for feature %s",
                     feature_id, exc_info=True)
