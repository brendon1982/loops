"""Shared stop-loop core for the ``feature_stop`` tool and the board API.

The feature stop is the per-card stop (``tools/feature_board/goal_stop_support.py``)
scoped to "the scheduler's current card belongs to this feature": the
scheduler runs one loop at a time, so a feature's loop is in flight
exactly when the scheduler's current card carries the feature's id.
The guard sequence lives here so the chat tool and the board API's
stop endpoint share one mechanism (no duplicated cancel-event logic).

The scheduler boundary is injected: callers pass the scheduler object
(``is_running`` / ``current_card_id`` / ``stop_current()``) they
resolved. Production callers resolve it through ``ralphman.paths``;
tests inject a fake. The module never imports ``ralphman`` at load
time — the ``CardNotFoundError`` fallback keeps it usable in a
standalone workspace.
"""

from __future__ import annotations

from tools.feature_board.goal_stop_support import MSG_NO_LOOP_RUNNING
from tools.feature_board.goal_stop_support import MSG_SCHEDULER_NOT_RUNNING
from tools.feature_board.goal_stop_support import request_stop

#: The guard messages, shared verbatim by the tool and the endpoint so
#: both surfaces report identical refusals.
MSG_NO_LOOP_FOR_FEATURE = "No loop is running for this feature."


def _card_not_found_error() -> type:
    """The store's CardNotFoundError class, or a local fallback.

    ``ralphman.board`` may be missing in a standalone workspace; the
    fallback keeps the isinstance check working (it simply never
    matches, and the caller's own lookup already failed by then).
    """
    try:
        from ralphman.board import CardNotFoundError
        return CardNotFoundError
    except ImportError:
        class CardNotFoundError(Exception):
            pass
        return CardNotFoundError


def feature_in_flight(store, feature_id: str, scheduler) -> bool:
    """True when the feature's goal loop is in flight.

    A loop is in flight when the scheduler is running and its current
    card belongs to the feature (the scheduler's current card is the
    feature's wip card while its loop runs).
    """
    if scheduler is None or not scheduler.is_running:
        return False
    current = scheduler.current_card_id
    if not current:
        return False
    try:
        card = store.get_card(current)
    except Exception as exc:  # noqa: BLE001 — degrade to "not in flight"
        if isinstance(exc, _card_not_found_error()):
            return False
        raise
    return card.get("feature_id") == feature_id


def stop_feature_loop(store, feature_id: str, scheduler):
    """Stop the feature's running loop; return (ok, message).

    ``store`` is the board store (``get_feature`` raises
    FeatureNotFoundError for an unknown id — the caller maps that to
    its own not-found surface). ``scheduler`` is the injected scheduler
    boundary (see module docstring). The cancel-event call is shared
    with the per-card stop through ``goal_stop_support.request_stop``.
    """
    try:
        store.get_feature(feature_id)
    except Exception as exc:  # noqa: BLE001 — degrade to a message
        if isinstance(exc, _feature_not_found_error()):
            return False, "Feature not found: %s" % feature_id
        raise
    if scheduler is None or not scheduler.is_running:
        return False, MSG_SCHEDULER_NOT_RUNNING
    if not feature_in_flight(store, feature_id, scheduler):
        return False, MSG_NO_LOOP_FOR_FEATURE
    return request_stop(None, scheduler)


def _feature_not_found_error() -> type:
    """The store's FeatureNotFoundError class, or a local fallback."""
    try:
        from ralphman.board import FeatureNotFoundError
        return FeatureNotFoundError
    except ImportError:
        class FeatureNotFoundError(Exception):
            pass
        return FeatureNotFoundError
