"""Feature archive endpoints: archive/unarchive and the archived listing.

Sibling of :mod:`ralphman.board_api.features` (same layout as
``chat_api.archive``): archiving moves a feature to the ``archived``
status — an archived feature disappears from the board columns and is
reachable only through the paged archived listing. The route bodies
for these endpoints live in :mod:`ralphman.board_api.routes_archive`;
the public names are re-exported from the package ``__init__``.
"""

from __future__ import annotations

import ralphman.paths as paths
from ralphman.events_log import contract

from ._common import (
    _publish_board,
    _publish_feature_transition,
    validate_feature_id,
)

#: Default and maximum page sizes for the archived listing. The route
#: parses the query string; this module enforces the bounds so the
#: store never receives a runaway limit (chat archive precedent).
ARCHIVED_PAGE_DEFAULT = 50
ARCHIVED_PAGE_MAX = 200


def archive_feature(feature_id: str) -> dict:
    """Archive a feature and publish ``feature_archived``.

    The store op is idempotent (re-archiving is a no-op) and guards a
    goal loop in flight (``ValueError`` — the route maps it to 409).
    The event is a feature-id event; the ``feature.transition`` topic
    fires like every other feature status change so the watch
    machinery sees the transition.
    """
    validate_feature_id(feature_id)
    store = paths.get_board_store()
    feature = store.archive_feature(feature_id)
    _publish_board("feature_archived", contract.make_feature_id_event(
        "feature_archived", feature_id))
    _publish_feature_transition(feature_id)
    return feature


def unarchive_feature(feature_id: str) -> dict:
    """Unarchive a feature and publish ``feature_unarchived``.

    Same idempotency and in-flight guard as
    :func:`archive_feature`; an unarchived feature returns to
    ``draft``.
    """
    validate_feature_id(feature_id)
    store = paths.get_board_store()
    feature = store.unarchive_feature(feature_id)
    _publish_board("feature_unarchived", contract.make_feature_id_event(
        "feature_unarchived", feature_id))
    _publish_feature_transition(feature_id)
    return feature


def list_archived_features(limit: int | None = None,
                           offset: int | None = None,
                           title_filter: str | None = None) -> dict:
    """Return one page of archived features plus the paging parameters.

    ``limit`` defaults to :data:`ARCHIVED_PAGE_DEFAULT` and is capped
    at :data:`ARCHIVED_PAGE_MAX`; ``offset`` defaults to 0. Negative
    values raise :class:`ValueError` (the route maps it to 400). The
    response echoes the paging parameters so the client can page
    without tracking them itself (chat archive precedent).
    """
    if limit is None:
        limit = ARCHIVED_PAGE_DEFAULT
    if offset is None:
        offset = 0
    if limit < 0 or offset < 0:
        raise ValueError("limit and offset must be non-negative.")
    limit = min(limit, ARCHIVED_PAGE_MAX)
    store = paths.get_board_store()
    return {
        "features": store.list_archived_features(
            limit, offset=offset, title_filter=title_filter),
        "limit": limit,
        "offset": offset,
    }
