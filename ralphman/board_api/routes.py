"""HTTP route bodies for the :mod:`board_api` package.

Extracted from the original ``board_api.py`` monolith (moved
verbatim out of ``server.py``): the ``handle_*``
functions the router in ``server.py`` delegates to for the
``/api/board`` paths.
"""

from __future__ import annotations

import json
from urllib.parse import unquote

from ._common import (
    _query_params,
    validate_card_id,
    validate_feature_id,
)
from .cards import (
    board_snapshot,
    card_events,
    card_history,
    card_iterations,
    create_board_card,
    delete_board_card,
    force_progress_board_card,
    get_board_card,
    move_board_card,
    stop_board_card,
    update_board_card,
)
from .features import (
    board_history,
    create_feature,
    delete_feature,
    feature_history,
    get_feature,
    list_features,
    move_feature,
    remove_feature_worktree,
    stop_feature,
    update_feature,
)
from .tags import (
    add_card_comment,
    card_comments,
    card_links,
    card_tags,
    set_card_comment_send_to_loop,
    update_card_tags,
)

# Reuse the module object ``_common`` resolved (it applies the
# plain-name preference), so the exception classes caught here are the
# ones the store actually raises.
from ._common import board_module


def handle_board_get(handler, path: str, parsed) -> None:
    """Serve GET /api/board, /api/board/history, /api/board/cards/... ."""
    if path == "/api/board":
        return handler._send_json({"columns": board_snapshot()})
    if path == "/api/board/features":
        return handler._send_json({"features": list_features()})
    if path.startswith("/api/board/features/"):
        return handle_feature_get(handler, path, parsed)
    if path == "/api/board/history":
        params = _query_params(parsed.query)
        try:
            limit = int(params.get("limit", "50"))
            offset = int(params.get("offset", "0"))
        except ValueError:
            return handler._send_error_json(
                "limit and offset must be integers.", 400)
        try:
            return handler._send_json({"history": board_history(
                limit=limit, offset=offset)})
        except ValueError as exc:
            return handler._send_error_json(str(exc), 400)
    if path.startswith("/api/board/cards/"):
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


def handle_feature_get(handler, path: str, parsed) -> None:
    """Serve GET /api/board/features/<id> and .../history."""
    parts = [p for p in unquote(
        path[len("/api/board/features/"):]).split("/") if p]
    try:
        feature_id = validate_feature_id(parts[0])
        if len(parts) == 1:
            return handler._send_json(get_feature(feature_id))
        if len(parts) == 2 and parts[1] == "history":
            return handler._send_json(
                {"history": feature_history(feature_id)})
        raise ValueError("Not found.")
    except board_module.FeatureNotFoundError as exc:
        return handler._send_error_json(str(exc), 404)
    except ValueError as exc:
        message = str(exc)
        if message == "Not found.":
            return handler._send_error_json(message, 404)
        if message.startswith("Feature not found"):
            return handler._send_error_json(message, 404)
        return handler._send_error_json(message, 400)


def handle_board_post(handler, path: str, parsed) -> None:
    """Serve POST /api/board/cards, .../move, .../stop, .../tags,
    .../comments."""
    if path == "/api/board/features":
        try:
            body = json.loads(handler._read_body() or b"{}")
            title = body.get("title", "")
            description = body.get("description", "")
            status = body.get("status")
            for name, value in (("title", title),
                                ("description", description),
                                ("status", status)):
                if value is not None and not isinstance(value, str):
                    raise ValueError("%s must be a string." % name)
            return handler._send_json(
                create_feature(title, description=description,
                               status=status), 201)
        except ValueError as exc:
            message = str(exc)
            if "Invalid feature status" in message:
                return handler._send_error_json(message, 400)
            return handler._send_error_json(message, 400)
    if path.startswith("/api/board/features/") \
            and path.endswith("/move"):
        feature_id = unquote(
            path[len("/api/board/features/"):-len("/move")])
        try:
            body = json.loads(handler._read_body() or b"{}")
            status = body.get("status")
            position = body.get("position")
            if status is not None and not isinstance(status, str):
                raise ValueError("status must be a string.")
            if position is not None:
                position = float(position)
            feature = move_feature(feature_id, status=status,
                                   position=position)
            return handler._send_json(feature)
        except board_module.FeatureNotFoundError as exc:
            return handler._send_error_json(str(exc), 404)
        except ValueError as exc:
            message = str(exc)
            if message.startswith("Feature not found"):
                return handler._send_error_json(message, 404)
            if message.startswith("Cannot move"):
                return handler._send_error_json(message, 409)
            return handler._send_error_json(message, 400)
    if path.startswith("/api/board/features/") \
            and path.endswith("/stop"):
        feature_id = unquote(
            path[len("/api/board/features/"):-len("/stop")])
        try:
            ok, message = stop_feature(feature_id)
        except board_module.FeatureNotFoundError as exc:
            return handler._send_error_json(str(exc), 404)
        except ValueError as exc:
            message = str(exc)
            if message.startswith("Feature not found"):
                return handler._send_error_json(message, 404)
            return handler._send_error_json(message, 409)
        return handler._send_json({"ok": ok, "message": message},
                                  200 if ok else 409)
    if path.startswith("/api/board/features/") \
            and path.endswith("/worktree/remove"):
        # Explicit worktree removal — never automatic on feature
        # status changes (unmerged commits would be destroyed).
        feature_id = unquote(
            path[len("/api/board/features/"):-len("/worktree/remove")])
        try:
            ok, message = remove_feature_worktree(feature_id)
        except board_module.FeatureNotFoundError as exc:
            return handler._send_error_json(str(exc), 404)
        except ValueError as exc:
            message = str(exc)
            if message.startswith("Feature not found"):
                return handler._send_error_json(message, 404)
            return handler._send_error_json(message, 409)
        return handler._send_json({"ok": ok, "message": message},
                                  200 if ok else 409)
    if path == "/api/board/cards":
        try:
            body = json.loads(handler._read_body() or b"{}")
            title = body.get("title", "")
            description = body.get("description", "")
            goal_text = body.get("goal", "")
            feature_id = body.get("feature_id")
            for name, value in (("title", title),
                                ("description", description),
                                ("goal", goal_text)):
                if not isinstance(value, str):
                    raise ValueError("%s must be a string." % name)
            if feature_id is not None and not isinstance(feature_id, str):
                raise ValueError("feature_id must be a string.")
            return handler._send_json(
                create_board_card(title, description=description,
                                  goal_text=goal_text,
                                  feature_id=feature_id), 201)
        except board_module.FeatureNotFoundError as exc:
            return handler._send_error_json(str(exc), 404)
        except ValueError as exc:
            return handler._send_error_json(str(exc), 400)
    if path.startswith("/api/board/cards/") \
            and path.endswith("/move"):
        card_id = unquote(path[len("/api/board/cards/"):-len("/move")])
        try:
            body = json.loads(handler._read_body() or b"{}")
            column = body.get("column")
            position = body.get("position")
            if column is not None and not isinstance(column, str):
                raise ValueError("column must be a string.")
            if position is not None:
                position = float(position)
            card = move_board_card(card_id, column=column,
                                   position=position)
            return handler._send_json(card)
        except board_module.CardNotFoundError as exc:
            return handler._send_error_json(str(exc), 404)
        except ValueError as exc:
            message = str(exc)
            if message.startswith("Card not found"):
                return handler._send_error_json(message, 404)
            if message.startswith("A wip card"):
                return handler._send_error_json(message, 409)
            return handler._send_error_json(message, 400)
    if path.startswith("/api/board/cards/") \
            and path.endswith("/stop"):
        card_id = unquote(path[len("/api/board/cards/"):-len("/stop")])
        try:
            ok, message = stop_board_card(card_id)
        except board_module.CardNotFoundError as exc:
            return handler._send_error_json(str(exc), 404)
        except ValueError as exc:
            message = str(exc)
            if message.startswith("Card not found"):
                return handler._send_error_json(message, 404)
            return handler._send_error_json(message, 409)
        return handler._send_json({"ok": ok, "message": message},
                                  200 if ok else 409)
    if path.startswith("/api/board/cards/") \
            and path.endswith("/force-progress"):
        card_id = unquote(
            path[len("/api/board/cards/"):-len("/force-progress")])
        try:
            ok, message = force_progress_board_card(card_id)
        except board_module.CardNotFoundError as exc:
            return handler._send_error_json(str(exc), 404)
        except ValueError as exc:
            message = str(exc)
            if message.startswith("Card not found"):
                return handler._send_error_json(message, 404)
            return handler._send_error_json(message, 409)
        return handler._send_json({"ok": ok, "message": message},
                                  200 if ok else 409)
    if path.startswith("/api/board/cards/") \
            and path.endswith("/tags"):
        card_id = unquote(path[len("/api/board/cards/"):-len("/tags")])
        try:
            body = json.loads(handler._read_body() or b"{}")
            add = body.get("add")
            remove = body.get("remove")
            for name, value in (("add", add), ("remove", remove)):
                if value is not None and (not isinstance(value, list)
                                          or any(not isinstance(v, str)
                                                 for v in value)):
                    raise ValueError("%s must be a list of strings." % name)
            result = update_card_tags(card_id, add=add, remove=remove)
            return handler._send_json(result)
        except board_module.CardNotFoundError as exc:
            return handler._send_error_json(str(exc), 404)
        except ValueError as exc:
            message = str(exc)
            if message.startswith("Card not found"):
                return handler._send_error_json(message, 404)
            return handler._send_error_json(message, 400)
    if path.startswith("/api/board/cards/") \
            and path.endswith("/send-to-loop") \
            and "/comments/" in path:
        # POST /api/board/cards/<id>/comments/<comment_id>/send-to-loop
        middle = path[len("/api/board/cards/"):-len("/send-to-loop")]
        card_id, _, comment_id = middle.rpartition("/comments/")
        card_id = unquote(card_id)
        try:
            comment_id = int(comment_id)
        except ValueError:
            return handler._send_error_json("Comment not found.", 404)
        try:
            body = json.loads(handler._read_body() or b"{}")
            send = body.get("send")
            if not isinstance(send, bool):
                raise ValueError("send must be a boolean.")
            comment = set_card_comment_send_to_loop(card_id, comment_id,
                                                    send)
            return handler._send_json(comment)
        except board_module.CardNotFoundError as exc:
            return handler._send_error_json(str(exc), 404)
        except ValueError as exc:
            message = str(exc)
            if message.startswith("Card not found") \
                    or message == "Comment not found.":
                return handler._send_error_json(message, 404)
            return handler._send_error_json(message, 400)
    if path.startswith("/api/board/cards/") \
            and path.endswith("/comments"):
        card_id = unquote(path[len("/api/board/cards/"):-len("/comments")])
        try:
            body = json.loads(handler._read_body() or b"{}")
            text = body.get("text")
            author = body.get("author")
            if text is not None and not isinstance(text, str):
                raise ValueError("text must be a string.")
            if author is not None and not isinstance(author, str):
                raise ValueError("author must be a string.")
            comment = add_card_comment(card_id, text, author=author)
            return handler._send_json(comment, 201)
        except board_module.CardNotFoundError as exc:
            return handler._send_error_json(str(exc), 404)
        except ValueError as exc:
            message = str(exc)
            if message.startswith("Card not found"):
                return handler._send_error_json(message, 404)
            return handler._send_error_json(message, 400)


def handle_feature_put(handler, path: str, parsed) -> None:
    """Serve PUT /api/board/features/<id> ."""
    feature_id = unquote(path[len("/api/board/features/"):])
    try:
        body = json.loads(handler._read_body() or b"{}")
        title = body.get("title")
        description = body.get("description")
        status = body.get("status")
        for name, value in (("title", title),
                            ("description", description),
                            ("status", status)):
            if value is not None and not isinstance(value, str):
                raise ValueError("%s must be a string." % name)
        feature = update_feature(feature_id, title=title,
                                 description=description, status=status)
        return handler._send_json(feature)
    except board_module.FeatureNotFoundError as exc:
        return handler._send_error_json(str(exc), 404)
    except ValueError as exc:
        message = str(exc)
        if message.startswith("Feature not found"):
            return handler._send_error_json(message, 404)
        return handler._send_error_json(message, 400)


def handle_feature_delete(handler, path: str, parsed) -> None:
    """Serve DELETE /api/board/features/<id> ."""
    feature_id = unquote(path[len("/api/board/features/"):])
    try:
        delete_feature(feature_id)
        return handler._send_json({"ok": True})
    except board_module.FeatureNotFoundError as exc:
        return handler._send_error_json(str(exc), 404)
    except ValueError as exc:
        message = str(exc)
        if message.startswith("Feature not found"):
            return handler._send_error_json(message, 404)
        return handler._send_error_json(message, 400)
    except OSError as exc:
        return handler._send_error_json(str(exc), 500)


def handle_board_put(handler, path: str, parsed) -> None:
    """Serve PUT /api/board/cards/... ."""
    card_id = unquote(path[len("/api/board/cards/"):])
    try:
        body = json.loads(handler._read_body() or b"{}")
        title = body.get("title")
        description = body.get("description")
        goal_text = body.get("goal")
        for name, value in (("title", title),
                            ("description", description),
                            ("goal", goal_text)):
            if value is not None and not isinstance(value, str):
                raise ValueError("%s must be a string." % name)
        card = update_board_card(card_id, title=title,
                                 description=description,
                                 goal_text=goal_text)
        return handler._send_json(card)
    except board_module.CardNotFoundError as exc:
        return handler._send_error_json(str(exc), 404)
    except ValueError as exc:
        message = str(exc)
        if message.startswith("Card not found"):
            return handler._send_error_json(message, 404)
        if "backlog" in message:
            return handler._send_error_json(message, 409)
        return handler._send_error_json(message, 400)


def handle_board_delete(handler, path: str, parsed) -> None:
    """Serve DELETE /api/board/cards/... ."""
    card_id = unquote(path[len("/api/board/cards/"):])
    try:
        delete_board_card(card_id)
        return handler._send_json({"ok": True})
    except board_module.CardNotFoundError as exc:
        return handler._send_error_json(str(exc), 404)
    except ValueError as exc:
        message = str(exc)
        if message.startswith("Card not found"):
            return handler._send_error_json(message, 404)
        if "goal_stop" in message:
            return handler._send_error_json(message, 409)
        return handler._send_error_json(message, 400)
    except OSError as exc:
        return handler._send_error_json(str(exc), 500)
