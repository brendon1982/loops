"""Card-route bodies for the :mod:`board_api` package.

Extracted from ``routes.py`` (route-group split) so the dispatcher
stays small: the ``/api/board/cards/...`` GET branch. Bodies were
moved verbatim — no behavior change.
"""

from __future__ import annotations

from urllib.parse import unquote

from ._common import (
    _query_params,
    board_module,
    validate_card_id,
)
from .cards import (
    card_events,
    card_history,
    card_iterations,
    get_board_card,
)
from .tags import (
    card_comments,
    card_links,
    card_tags,
)


def handle_card_get(handler, path: str, parsed) -> None:
    """Serve GET /api/board/cards/<id> and .../events|history|... ."""
    parts = [p for p in unquote(
        path[len("/api/board/cards/"):]).split("/") if p]
    try:
        card_id = validate_card_id(parts[0])
        if len(parts) == 1:
            return handler._send_json(get_board_card(card_id))
        if len(parts) == 2 and parts[1] == "events":
            after_seq = 0
            limit = 200
            params = _query_params(parsed.query)
            if "after_seq" in params:
                after_seq = int(params["after_seq"])
            if "limit" in params:
                limit = int(params["limit"])
            if after_seq < 0 or limit < 0:
                raise ValueError("after_seq and limit must be >= 0.")
            return handler._send_json(
                card_events(card_id, after_seq=after_seq, limit=limit))
        if len(parts) == 2 and parts[1] == "history":
            return handler._send_json(
                {"history": card_history(card_id)})
        if len(parts) == 2 and parts[1] == "iterations":
            return handler._send_json(
                {"iterations": card_iterations(card_id)})
        if len(parts) == 2 and parts[1] == "tags":
            return handler._send_json({"tags": card_tags(card_id)})
        if len(parts) == 2 and parts[1] == "links":
            return handler._send_json({"links": card_links(card_id)})
        if len(parts) == 2 and parts[1] == "comments":
            return handler._send_json(
                {"comments": card_comments(card_id)})
        raise ValueError("Not found.")
    except board_module.CardNotFoundError as exc:
        return handler._send_error_json(str(exc), 404)
    except ValueError as exc:
        message = str(exc)
        if message == "Not found.":
            return handler._send_error_json(message, 404)
        if message.startswith("Card not found"):
            return handler._send_error_json(message, 404)
        return handler._send_error_json(message, 400)
