"""Feature endpoints for the :mod:`board_api` package.

Extracted from the original ``board_api.py`` monolith:
feature CRUD + move + stop + history, plus the board-wide history
paging endpoint. Features mirror the card endpoints, with SSE
publishes on the shared ``board`` channel (``feature_updated``,
``feature_moved``, ``feature_deleted``, ``feature_stop_requested``;
``feature_created`` is published by the store itself) so the board view
re-renders live.
"""

from __future__ import annotations

import time

import ralphman.paths as paths
from ralphman.events_log import contract

from ._common import (
    _publish_board,
    _publish_feature_transition,
    validate_feature_id,
)


def _feature_cards_payload(store, feature_id: str) -> list[dict]:
    """The feature's cards as {id, title, column, blocked} dicts.

    Ordered by predicted run order (the store's
    ``run_order_for_feature``): the wip card first, then ready todo
    cards in the scheduler's pick order, then blocked todo chains sunk
    as a unit, then done/failed, and unlinked backlog goals last. The
    ``blocked`` flag is the scheduler's blocked rule (a todo card with
    an unmet ``depends_on`` target). The client renders the list in
    payload order; it never sorts.
    """
    return [
        {"id": card["id"], "title": card["title"], "column": card["column"],
         "blocked": bool(card["blocked"])}
        for card in store.run_order_for_feature(feature_id)
    ]


def list_features() -> list[dict]:
    """The live features (non-archived) with their status and cards.

    Archived features are filtered out: the live-columns endpoint is
    the board view's column source, and an archived feature lives only
    in the paged archived listing
    (``GET /api/board/features/archived``) — it must never land in a
    board column. The store's ``list_features`` stays unfiltered (the
    scheduler, the coordinator, and the search index need the full
    roster); this is the view-layer exclusion.
    """
    store = paths.get_board_store()
    features = []
    for feature in store.list_features():
        if feature["status"] == "archived":
            continue
        entry = dict(feature)
        entry["cards"] = _feature_cards_payload(store, feature["id"])
        features.append(entry)
    return features


def create_feature(title: str, description: str = "",
                   status: str | None = None) -> dict:
    """Create a feature (default status ``draft``)."""
    title = (title or "").strip()
    if not title:
        raise ValueError("Feature title must not be empty.")
    store = paths.get_board_store()
    kwargs = {}
    if status is not None:
        kwargs["status"] = status
    feature = store.create_feature(title, description=description or "",
                                   **kwargs)
    # The feature_created event is published by the store itself
    # (BoardStore.create_feature) — the HTTP layer must not publish it
    # again or every create would emit two events.
    return feature


def get_feature(feature_id: str) -> dict:
    """The feature record plus its cards."""
    validate_feature_id(feature_id)
    store = paths.get_board_store()
    feature = store.get_feature(feature_id)  # FeatureNotFoundError -> 404
    feature["cards"] = _feature_cards_payload(store, feature_id)
    return feature


def update_feature(feature_id: str, title: str | None = None,
                   description: str | None = None,
                   status: str | None = None) -> dict:
    """Edit a feature's title/description/status and publish the event.

    A status change is a movement: it publishes ``feature_moved`` (the
    board view re-renders the feature in its new column); text-only
    edits publish ``feature_updated``.
    """
    validate_feature_id(feature_id)
    store = paths.get_board_store()
    feature = store.update_feature(feature_id, title=title,
                                   description=description, status=status)
    if status is not None:
        _publish_board("feature_moved", contract.make_feature_event(
            "feature_moved", feature))
        # Internal topic: the watch machinery's hook
        # path for feature status transitions.
        _publish_feature_transition(feature_id)
    else:
        _publish_board("feature_updated", contract.make_feature_event(
            "feature_updated", feature))
    return feature


def delete_feature(feature_id: str) -> None:
    """Delete a feature (cascade policy lives in the store) + publish."""
    validate_feature_id(feature_id)
    paths.get_board_store().delete_feature(feature_id)
    _publish_board("feature_deleted", contract.make_feature_id_event(
        "feature_deleted", feature_id))


def _feature_in_flight(store, feature_id: str) -> bool:
    """True when one of the feature's goal loops is in flight.

    Thin wrapper over the shared core (``tools/feature_board/feature_stop_support.py``)
    so the move guard and the stop endpoint stay in sync with the
    ``feature_stop`` chat tool; the scheduler is resolved from
    ``ralphman.paths``.
    """
    from tools.feature_board.feature_stop_support import feature_in_flight
    return feature_in_flight(store, feature_id, paths.scheduler)


def move_feature(feature_id: str, status: str | None = None,
                 position: float | None = None) -> dict:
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
    if status != feature["status"]:
        feature = store.update_feature(feature_id, status=status)
    if position is not None:
        _set_feature_position(store, feature_id, float(position))
        feature = store.get_feature(feature_id)
    _publish_board("feature_moved", contract.make_feature_event(
        "feature_moved", feature))
    # Internal topic: the watch machinery's hook
    # path for feature status transitions (user-driven moves).
    _publish_feature_transition(feature_id)
    return feature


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
    from tools.feature_board.feature_stop_support import stop_feature_loop
    ok, message = stop_feature_loop(store, feature_id, paths.scheduler)
    if not ok:
        return False, message
    _publish_board("feature_stop_requested",
                   contract.make_feature_id_event(
                       "feature_stop_requested", feature_id))
    return True, "Loop stop requested."


def remove_feature_worktree(feature_id: str) -> tuple[bool, str]:
    """EXPLICIT worktree removal for a feature (manual/API only).

    Removal is never automatic: the merge agent may not have run when
    a feature completes, and destroying the worktree then would lose
    unmerged commits. This endpoint is the removal path; it delegates
    to the coordinator (built via ``scheduler_service`` on first use).
    A feature with no worktree is a successful no-op.
    """
    validate_feature_id(feature_id)
    store = paths.get_board_store()
    before = store.get_feature(feature_id)  # existence check -> 404
    if paths.coordinator is None:
        from ralphman.scheduler_service import get_coordinator
        get_coordinator()
    updated = paths.coordinator.remove_feature_worktree(feature_id)
    removed = before.get("worktree_path") and not updated.get(
        "worktree_path")
    _publish_board("feature_updated", contract.make_feature_event(
        "feature_updated", updated))
    if removed:
        return True, "Worktree removed."
    return True, "Feature has no worktree."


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
