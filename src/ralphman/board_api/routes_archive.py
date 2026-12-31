"""Route bodies for the feature-archive endpoints.

Sibling of :mod:`ralphman.board_api.routes` (extracted to keep both
modules well under the file-size guardrail): the ``handle_*`` bodies
for ``GET /api/board/features/archived`` and the archive/unarchive
mutations. ``routes.handle_board_get`` and ``routes.handle_board_post``
delegate here for those exact paths.
"""

from __future__ import annotations

from ._common import _query_params, board_module
from .features_archive import (
    archive_feature,
    list_archived_features,
    unarchive_feature,
)


def handle_archived_get(handler, parsed) -> None:
    """Serve GET /api/board/features/archived (paged, title-filtered).

    ``limit``/``offset`` parse as integers (garbage or negatives are
    400s); ``title`` is optional and filters through the store's FTS
    index. The caller must dispatch this BEFORE the generic
    ``/api/board/features/<id>`` branch or "archived" would be parsed
    as a feature id.
    """
    params = _query_params(parsed.query)
    try:
        limit = int(params["limit"]) if "limit" in params else None
        offset = int(params["offset"]) if "offset" in params else None
    except ValueError:
        return handler._send_error_json(
            "limit and offset must be integers.", 400)
    try:
        return handler._send_json(list_archived_features(
            limit=limit, offset=offset, title_filter=params.get("title")))
    except ValueError as exc:
        return handler._send_error_json(str(exc), 400)


def handle_feature_archive_post(handler, feature_id: str, action: str) -> None:
    """Serve POST /api/board/features/<id>/archive and .../unarchive.

    ``action`` is ``"archive"`` or ``"unarchive"``. Unknown ids are
    404s (the id validation and the store both raise); a goal loop in
    flight is a 409 (the store refuses with a ``Cannot archive``
    ``ValueError``).
    """
    body_fn = archive_feature if action == "archive" else unarchive_feature
    try:
        return handler._send_json(body_fn(feature_id))
    except board_module.FeatureNotFoundError as exc:
        return handler._send_error_json(str(exc), 404)
    except ValueError as exc:
        message = str(exc)
        if message.startswith("Feature not found"):
            return handler._send_error_json(message, 404)
        if message.startswith("Cannot archive"):
            return handler._send_error_json(message, 409)
        return handler._send_error_json(message, 400)
