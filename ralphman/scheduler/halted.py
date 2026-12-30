"""Shared halted-feature payload for the scheduler status surfaces.

Single implementation of the halt naming used by both the scheduler's
``scheduler_status`` publish (:mod:`scheduler.publish`) and the status
API's ``halted`` field (:mod:`scheduler_service.status`). The status
service imports from here — never the other way around — so the layering
(scheduler must not import scheduler_service) is respected.
"""

from __future__ import annotations


def halted_payload(store) -> dict | None:
    """Name the feature halting the queue, or ``None`` when nothing is.

    The halt condition mirrors the scheduler's eligibility gate (the
    pick snapshot's ``queue_blocked`` rule): any live (non-archived)
    feature in ``attention`` status or with the ``needs_attention`` flag set
    blocks the whole queue. When several features are flagged, the one
    with the lowest position names the halt deterministically (the
    same order the coordinator's FIFO pick key uses).

    Degrades to ``None`` when the feature list cannot be read (the
    status surface must never fail because of the halt scan).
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
