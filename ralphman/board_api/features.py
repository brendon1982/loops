"""Feature endpoints for the :mod:`board_api` package.

Extracted from the original ``board_api.py`` monolith (goal 11):
feature CRUD + move + stop + history, plus the board-wide history
paging endpoint. Features mirror the card endpoints, with SSE
publishes on the shared ``board`` channel (``feature_created``,
``feature_updated``, ``feature_moved``, ``feature_deleted``,
``feature_stop_requested``) so the board view re-renders live.
"""

from __future__ import annotations

import time

import paths

from ._common import (
    _publish_board,
    _publish_feature_transition,
    board_module,
    validate_feature_id,
)


def _feature_cards_payload(store, feature_id: str) -> list[dict]:
    """The feature's cards as {id, title, column} dicts, board order."""
    return [
        {"id": card["id"], "title": card["title"], "column": card["column"]}
        for card in store.cards_for_feature(feature_id)
    ]


def _feature_pipeline_payload(store, feature_id: str) -> dict:
    """The feature's pipeline runs and proposals (board view, goal 15).

    Read-only summary data for the feature dialog: runs (round, status,
    timestamps, outcome) and proposals (title, status, materialized card
    id). The rich per-step rendering (goal 16) reads the dedicated
    ``/pipeline`` endpoint; this summary stays cheap so the board list
    does not pay for step data.
    """
    runs = [
        {"id": run["id"], "round": run["round"], "status": run["status"],
         "started": run["started"], "finished": run["finished"],
         "outcome": run["outcome"]}
        for run in store.list_pipeline_runs(feature_id)
    ]
    proposals = [
        {"id": proposal["id"], "run_id": proposal["run_id"],
         "title": proposal["title"], "status": proposal["status"],
         "materialized_card_id": proposal["materialized_card_id"]}
        for proposal in store.list_proposals(feature_id)
    ]
    return {"runs": runs, "proposals": proposals}


def list_features() -> list[dict]:
    """All features with status, position, needs_attention, and their cards.

    Each entry also carries a ``pipeline`` summary (runs + proposals) so
    the features-first board can render the goal-count summary, the
    round counter, and the feature dialog's pipeline section without a
    second round trip.
    """
    store = paths.get_board_store()
    features = []
    for feature in store.list_features():
        entry = dict(feature)
        entry["cards"] = _feature_cards_payload(store, feature["id"])
        entry["pipeline"] = _feature_pipeline_payload(store, feature["id"])
        features.append(entry)
    return features


def create_feature(title: str, description: str = "",
                   status: str = None) -> dict:
    """Create a feature (default status ``draft``) and publish the event."""
    title = (title or "").strip()
    if not title:
        raise ValueError("Feature title must not be empty.")
    store = paths.get_board_store()
    kwargs = {}
    if status is not None:
        kwargs["status"] = status
    feature = store.create_feature(title, description=description or "",
                                   **kwargs)
    _publish_board("feature_created", {"feature": feature})
    return feature


def get_feature(feature_id: str) -> dict:
    """The feature record plus its cards and pipeline summary."""
    validate_feature_id(feature_id)
    store = paths.get_board_store()
    feature = store.get_feature(feature_id)  # FeatureNotFoundError -> 404
    feature["cards"] = _feature_cards_payload(store, feature_id)
    feature["pipeline"] = _feature_pipeline_payload(store, feature_id)
    return feature


def update_feature(feature_id: str, title: str = None,
                   description: str = None, status: str = None) -> dict:
    """Edit a feature's title/description/status and publish the event.

    A status change is a movement: it publishes ``feature_moved`` (the
    board view re-renders the feature in its new column); text-only
    edits publish ``feature_updated``.
    """
    validate_feature_id(feature_id)
    store = paths.get_board_store()
    if status == "complete":
        _guard_completion(store, feature_id)
    feature = store.update_feature(feature_id, title=title,
                                   description=description, status=status)
    if status is not None:
        _publish_board("feature_moved", {"feature": feature})
        # Internal topic (goal 27 taxonomy): the watch machinery's hook
        # path for feature status transitions.
        _publish_feature_transition(feature_id)
    else:
        _publish_board("feature_updated", {"feature": feature})
    return feature


def delete_feature(feature_id: str) -> None:
    """Delete a feature (cascade policy lives in the store) + publish."""
    validate_feature_id(feature_id)
    paths.get_board_store().delete_feature(feature_id)
    _publish_board("feature_deleted", {"featureId": feature_id})


def _feature_in_flight(store, feature_id: str) -> bool:
    """True when one of the feature's goal loops is in flight.

    A loop is in flight when the in-server scheduler is running and its
    current card belongs to the feature (the scheduler's current card is
    the feature's wip card while its loop runs).
    """
    sched = paths.scheduler
    if sched is None or not sched.is_running:
        return False
    current = sched.current_card_id
    if not current:
        return False
    try:
        card = store.get_card(current)
    except board_module.CardNotFoundError:
        return False
    return card.get("feature_id") == feature_id


def move_feature(feature_id: str, status: str = None,
                 position: float = None) -> dict:
    """Move a feature to another status and/or position (user-driven).

    Settled policy: a feature may be moved between any statuses except
    out of ``running`` while one of its goal loops is in flight; the
    user stops the feature first (``stop_feature``), then may move it.
    """
    validate_feature_id(feature_id)
    store = paths.get_board_store()
    feature = store.get_feature(feature_id)
    if status is None:
        status = feature["status"]
    if feature["status"] == "running" and status != "running" \
            and _feature_in_flight(store, feature_id):
        raise ValueError(
            "Cannot move a feature out of running while one of its goal "
            "loops is in flight; stop the feature first.")
    if status == "complete":
        _guard_completion(store, feature_id)
    if status != feature["status"]:
        feature = store.update_feature(feature_id, status=status)
    if position is not None:
        _set_feature_position(store, feature_id, float(position))
        feature = store.get_feature(feature_id)
    _publish_board("feature_moved", {"feature": feature})
    # Internal topic (goal 27 taxonomy): the watch machinery's hook
    # path for feature status transitions (user-driven moves).
    _publish_feature_transition(feature_id)
    return feature


def _guard_completion(store, feature_id: str) -> None:
    """Refuse to complete a feature whose latest pipeline run is bad.

    Goal 24: a feature may only move to ``complete`` when its latest
    pipeline run finished with status ``complete``. A latest run that
    is ``failed`` or ``stopped`` (or still ``running``) blocks the
    transition — a failed pipeline must never be papered over by a
    completion, whether the move comes from the coordinator, a rollup
    re-evaluation, or a manual status change.
    """
    runs = store.list_pipeline_runs(feature_id)
    if not runs:
        return
    latest = runs[-1]
    if latest["status"] in ("failed", "stopped", "running"):
        raise ValueError(
            "Cannot complete feature %s: its latest pipeline run is %s."
            % (feature_id, latest["status"]))


def _set_feature_position(store, feature_id: str, position: float) -> None:
    """Set a feature's position directly (the store has no reorder API).

    Positions are REAL midpoint slots (see ``board.BoardStore``); a pure
    reposition is not a status change, so no history row is written —
    the same convention as card reordering within a column.
    """
    with store._board() as conn:
        conn.execute("UPDATE features SET position = ?, updated = ? "
                     "WHERE id = ?", (position, time.time(), feature_id))


def stop_feature(feature_id: str) -> tuple[bool, str]:
    """Stop the feature's currently running goal loop.

    Same mechanism as the per-card stop (the scheduler's cancel event),
    scoped to the feature's wip card: the request is refused unless the
    scheduler is running a loop for one of the feature's cards. After
    the stop lands (the goal card leaves ``wip``), the feature becomes
    movable again.
    """
    validate_feature_id(feature_id)
    store = paths.get_board_store()
    store.get_feature(feature_id)  # existence check -> 404
    sched = paths.scheduler
    if sched is None or not sched.is_running:
        return False, "Scheduler is not running."
    if not _feature_in_flight(store, feature_id):
        return False, "No loop is running for this feature."
    if not sched.stop_current():
        return False, "No loop is running."
    _publish_board("feature_stop_requested", {"featureId": feature_id})
    return True, "Loop stop requested."


def feature_history(feature_id: str) -> list[dict]:
    """The feature's status history, oldest first.

    Feature history rows live in ``card_history`` (the feature id as
    ``card_id``) and survive feature deletion by design.
    """
    validate_feature_id(feature_id)
    return paths.get_board_store().feature_history(feature_id)


def board_history(limit: int = 50, offset: int = 0) -> list[dict]:
    """Board-wide movement history, newest first, for paging."""
    return paths.get_board_store().board_history(limit=limit, offset=offset)