#!/usr/bin/env python3
"""Best-effort durable/SSE publishing helpers for the coordinator.

Every publish path in the coordinator is deliberately best-effort: a
pipeline run must never die because the event bus hiccuped (the UI
reconciles from the paged endpoints and the board refresh regardless),
and the scheduler hooks must never raise into the scheduler thread.
"""

from __future__ import annotations

import logging

try:
    from ralphman import board_api as board_api_module
    from ralphman import events_log
    from events_log import contract
except ImportError:  # running with ralphman/ itself on sys.path (server)
    import board_api as board_api_module
    import events_log
    from events_log import contract

from .constants import PIPELINE_INTERRUPTED_EVENT, RECOVERY_ERROR

logger = logging.getLogger("ralphman.coordinator")


def publish_pipeline(feature_id: str, event_type: str,
                     payload: dict) -> None:
    """Publish one pipeline event on the feature's SSE channel.

    Best-effort: a pipeline run must never die because the event
    bus hiccuped (the UI reconciles from the paged endpoints and
    the board refresh regardless).
    """
    try:
        board_api_module._publish_pipeline(feature_id, event_type,
                                           payload)
    except Exception:  # noqa: BLE001 - publishing is best-effort
        logger.debug(
            "coordinator: pipeline publish failed for feature %s "
            "(event %s)",
            feature_id, event_type, exc_info=True)


def publish_event_row(feature_id: str, run_id: int,
                      row: dict) -> None:
    """Publish one raw ``pipeline_events`` row for live transcripts.

    The row dict comes from the sink's ``on_event`` callback; the
    payload carries the camelCase shape the board UI reads
    (``stepId``, ``seq``, ``kind``, ``payload``, ``iteration``).
    """
    publish_pipeline(feature_id, "pipeline_event", {
        "featureId": feature_id,
        "runId": run_id,
        "stepId": row.get("step_id"),
        "seq": row.get("seq"),
        "iteration": row.get("iteration"),
        "kind": row.get("kind"),
        "step": row.get("step"),
        "payload": row.get("payload"),
        "created": row.get("created"),
    })


def publish_reviewable(feature_id: str, card: dict) -> None:
    """Publish the ``feature.reviewable`` handoff event.

    Best-effort: the durable publish is the handoff to the
    pipeline consumer, and the hook must never raise into the
    scheduler. When the publish fails the feature is stranded in
    ``reviewing`` with no pipeline queued; the failure is logged
    at warning level (with the feature id) so it is diagnosable.
    Re-triggering the round is a deliberate operator action
    (e.g. the ``feature_rerun_pipeline`` chat tool, once it
    exists); it is never automatic — neither the housekeeping
    sweep nor crash recovery re-triggers anything.
    """
    try:
        # The payload shape comes from the contract module.
        events_log.publish(
            events_log.FEATURE_REVIEWABLE_TOPIC,
            events_log.FEATURE_REVIEWABLE_TOPIC,
            contract.make_feature_reviewable(feature_id,
                                             card.get("id")))
    except Exception:  # noqa: BLE001 - the hook must not raise
        logger.warning(
            "coordinator: feature.reviewable publish failed for "
            "feature %s (card %s); the feature stays reviewing with "
            "no pipeline queued",
            feature_id, card.get("id"), exc_info=True)


def publish_interrupted(feature_id: str, run: dict) -> None:
    """Publish the durable ``pipeline.interrupted`` event.

    The event rides the feature's channel (the UI reconciles from
    the feature view) and the board channel (wrapped as
    ``{type, data}``, the ``scheduler_status`` convention), so the
    board view sees the interruption without a second
    subscription. Best-effort: recovery must never die because the
    publish hiccuped.
    """
    # The payload shape comes from the contract module.
    payload = contract.make_pipeline_interrupted(
        feature_id, run["id"], run.get("round"), RECOVERY_ERROR)
    try:
        # Publish directly on the durable log (the feature channel
        # plus the board channel, the ``{type, data}``
        # convention). Deliberately NOT via
        # ``board_api._publish_pipeline``: the board_api module may
        # be a distinct import object whose default log differs
        # from the coordinator's ``events_log``, and the
        # durable row is the point of the event.
        events_log.publish(
            events_log.FEATURE_CHANNEL_PREFIX + feature_id,
            PIPELINE_INTERRUPTED_EVENT, payload)
        mirror = contract.make_board_mirror(PIPELINE_INTERRUPTED_EVENT,
                                            payload)
        events_log.publish(
            events_log.BOARD_CHANNEL, PIPELINE_INTERRUPTED_EVENT, mirror)
    except Exception:  # noqa: BLE001 - recovery never dies here
        logger.debug(
            "coordinator: pipeline.interrupted publish failed for "
            "feature %s", feature_id, exc_info=True)