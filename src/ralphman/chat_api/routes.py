"""HTTP route bodies for the ``/api/chats`` endpoints.

Extracted from the package facade (``chat_api/__init__``) to keep file-size
guardrail. The handlers are thin: they parse the request, call the
``chat_api`` helpers, and map exceptions to status codes. All chat
logic (store access, message send, turn management) stays in
``chat_api``.
"""

from __future__ import annotations

import base64
import binascii
import json
from urllib.parse import parse_qs, unquote

import ralphman.ask_agent_templates as ask_agent_templates
import ralphman.paths as paths
from ralphman.board import CardNotFoundError, FeatureNotFoundError
from ralphman.chats import ChatNotFoundError, QueueFullError

# Sibling route-group modules within the chat_api package. The facade
# (``chat_api/__init__``) re-exports the turn/archive/branch entry
# points at the bottom of the file, so this module imports it lazily
# inside the route bodies (the ``chat_api.<fn>`` call sites below) to
# avoid a circular import; the two siblings imported at module level
# do not participate in that cycle.
from . import explain_command as chat_api_explain_command
from . import image_file as chat_api_image_file
from . import status as chat_api_status
from . import subagents as chat_api_subagents

#: Body-size allowance for the chat messages route. Base64 inflates the
#: decoded payload by ~33%, so the allowance is the configured image
#: limit plus that overhead (plus slack for JSON quoting and the text
#: field). Other routes keep the handler's default cap.
_MESSAGES_BODY_SLACK_BYTES = 1024 * 1024


def _messages_body_limit() -> int:
    """Return the request-body cap for the chat messages route."""
    # Lazy: the facade re-exports this module's names at the bottom of
    # ``chat_api/__init__``, so a module-level import would be circular.
    import ralphman.chat_api as chat_api
    limit_mb = int(chat_api.get_settings().get("chatImageMaxSizeMB", 10))
    return int(limit_mb * 1024 * 1024 * 4 // 3) + _MESSAGES_BODY_SLACK_BYTES


def _body_too_large_error(exc) -> str:
    """Turn the handler's generic body-cap error into a route-specific one.

    The handler raises ``ValueError("Request body too large.")`` when the
    request exceeds the cap. On the chat messages route that almost always
    means a single attachment exceeds the configured image limit, so the
    message names the limit instead of being generic.
    """
    import ralphman.chat_api as chat_api
    if str(exc) == "Request body too large.":
        limit_mb = int(
            chat_api.get_settings().get("chatImageMaxSizeMB", 10))
        return ("Request body too large: an attachment exceeds the "
                "configured image limit of %d MB." % limit_mb)
    return str(exc)


def _validate_attachments(attachments, max_bytes: int) -> list:
    """Validate the ``attachments`` list of a chat send request.

    Each entry must be a dict with a string ``name``, a ``mime``
    starting with ``image/``, and base64 ``data`` whose decoded size
    does not exceed ``max_bytes``. Returns the cleaned list (empty
    input becomes ``None``). Raises :class:`ValueError` naming the
    offending image on any violation.
    """
    if attachments is None:
        return None
    if not isinstance(attachments, list):
        raise ValueError("Attachments must be a list.")
    cleaned = []
    for index, entry in enumerate(attachments):
        label = "attachment %d" % index
        if not isinstance(entry, dict):
            raise ValueError("Attachment %d must be an object." % index)
        name = entry.get("name")
        if isinstance(name, str) and name.strip():
            label = name.strip()
        mime = entry.get("mime")
        if not isinstance(mime, str) or not mime.startswith("image/"):
            raise ValueError(
                "Attachment %s must be an image (mime must start with "
                "'image/')." % label)
        data = entry.get("data")
        if not isinstance(data, str) or not data:
            raise ValueError("Attachment %s must carry base64 data." % label)
        try:
            raw = base64.b64decode(data, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError(
                "Attachment %s has invalid base64 data." % label) from exc
        if len(raw) > max_bytes:
            raise ValueError(
                "Attachment %s is too large: %d bytes exceeds the "
                "%d MB limit." % (label, len(raw), max_bytes // (1024 * 1024)))
        cleaned.append({"name": name.strip() if isinstance(name, str) else "",
                        "mime": mime, "data": data})
    return cleaned or None


def handle_chats_get(handler, path: str, parsed) -> None:
    """Serve GET /api/chats, /api/chats/<id> and .../queued."""
    import ralphman.chat_api as chat_api
    if path == "/api/chats":
        return handler._send_json({"chats": chat_api.list_chats()})
    if path == "/api/chats/ask-agent/options":
        # The declarative option maps are the single source of truth:
        # the ask-agent menu renders from them, so no JS copy drifts.
        # Checked before the generic /api/chats/<id> branch below.
        return handler._send_json(ask_agent_templates.OPTION_MAPS)
    if path == "/api/chats/archived":
        # The archived listing. Checked BEFORE the generic
        # /api/chats/<id> branch below: without this, "archived"
        # would parse as a chat id and 404.
        return _handle_archived_list(handler, parsed)
    if path == "/api/chats/do-later":
        # The do-later listing — same pre-emption reason as archived
        # above: without this branch "do-later" parses as a chat id.
        return _handle_do_later_list(handler, parsed)
    if path.startswith("/api/chats/") and path.endswith("/queued"):
        chat_id = unquote(path[len("/api/chats/"):-len("/queued")])
        try:
            queued = paths.get_chat_store().list_queued(chat_id)
            return handler._send_json({"queued": queued})
        except ChatNotFoundError as exc:
            return handler._send_error_json(str(exc), 404)
        except ValueError as exc:
            return handler._send_error_json(str(exc), 400)
    if path.startswith("/api/chats/"):
        # Subagent surfaces (runs list + per-run event stream). Checked
        # before the generic /api/chats/<id> branch below.
        parts = [p for p in unquote(path[len("/api/chats/"):]).split("/") if p]
        if len(parts) == 2 and parts[1] == "subagent-runs":
            try:
                runs = chat_api_subagents.subagent_runs_for_chat(parts[0])
                return handler._send_json({"runs": runs})
            except ChatNotFoundError as exc:
                return handler._send_error_json(str(exc), 404)
        if len(parts) == 4 and parts[1] == "subagent-runs" \
                and parts[3] == "events":
            params = parse_qs(parsed.query)
            try:
                after_seq = int(params.get("after_seq", ["0"])[0])
                limit = int(params.get(
                    "limit", [str(chat_api_subagents.EVENTS_PAGE_LIMIT)])[0])
                if after_seq < 0 or limit < 0:
                    raise ValueError("after_seq and limit must be >= 0.")
                return handler._send_json(
                    chat_api_subagents.subagent_run_events(
                        parts[0], parts[2], after_seq=after_seq, limit=limit))
            except ChatNotFoundError as exc:
                return handler._send_error_json(str(exc), 404)
            except ValueError as exc:
                return handler._send_error_json(str(exc), 400)
    if path.startswith("/api/chats/"):
        chat_id = unquote(path[len("/api/chats/"):])
        try:
            return handler._send_json(chat_api.get_chat(chat_id))
        except ChatNotFoundError as exc:
            return handler._send_error_json(str(exc), 404)
        except ValueError as exc:
            return handler._send_error_json(str(exc), 400)


def _handle_archived_list(handler, parsed) -> None:
    """Serve GET /api/chats/archived?limit=&offset=&title=.

    The archived listing's paging parameters are parsed here (non-int
    and negative values raise ValueError -> 400); the helper applies
    the default/cap bounds and returns ``{chats, limit, offset}``.
    """
    import ralphman.chat_api as chat_api
    params = parse_qs(parsed.query)

    def _param(name: str):
        raw = params.get(name, [None])[0]
        if raw is None or raw == "":
            return None
        return int(raw)

    try:
        result = chat_api.list_archived_chats(
            limit=_param("limit"), offset=_param("offset"),
            title_filter=params.get("title", [None])[0])
        return handler._send_json(result)
    except ValueError as exc:
        return handler._send_error_json(str(exc), 400)


def _handle_do_later_list(handler, parsed) -> None:
    """Serve GET /api/chats/do-later?limit=&offset=&title=.

    Paging parameters are parsed here (non-int and negative values
    raise ValueError -> 400); the helper applies the default/cap
    bounds and returns ``{chats, limit, offset}``. Mirrors
    :func:`_handle_archived_list` for the ``do_later`` status.
    """
    params = parse_qs(parsed.query)

    def _param(name: str):
        raw = params.get(name, [None])[0]
        if raw is None or raw == "":
            return None
        return int(raw)

    try:
        result = chat_api_status.list_do_later_chats(
            limit=_param("limit"), offset=_param("offset"),
            title_filter=params.get("title", [None])[0])
        return handler._send_json(result)
    except ValueError as exc:
        return handler._send_error_json(str(exc), 400)


def _handle_ask_agent(handler) -> None:
    """Serve POST /api/chats/ask-agent: resolve the card's chat, seed it.

    The ask-agent logic lives server-side (``chat_api.ask_agent_chat``);
    the route only parses, delegates and maps errors: bad input -> 400,
    unknown card/feature -> 404 (the board store's not-found types).
    """
    import ralphman.chat_api as chat_api
    try:
        body = json.loads(handler._read_body() or b"{}")
        card_id = chat_api.ask_agent_card_id(body)
        card_kind = chat_api.ask_agent_card_kind(body)
        option = body.get("option")
        if not isinstance(option, str) or not option.strip():
            raise ValueError("option must be a non-empty string.")
        question_text = body.get("question_text", "")
        if not isinstance(question_text, str):
            raise ValueError("question_text must be a string.")
        result = chat_api.ask_agent_chat(card_id, card_kind, option.strip(),
                                         question_text)
        return handler._send_json(result, 202)
    except ValueError as exc:
        return handler._send_error_json(str(exc), 400)
    except (CardNotFoundError, FeatureNotFoundError) as exc:
        # Unknown card/feature id: the same 404 the board routes use.
        return handler._send_error_json(str(exc), 404)


def _handle_branch_chat(handler, path: str) -> None:
    """Serve POST /api/chats/<id>/branch with body ``{"atSeq": int}``.

    Validates the cut parameter (present, a non-bool int, >= 1) then
    delegates to ``chat_api.branch_chat``; the store's cut validation
    (``BranchCutInvalidError``, a ValueError subclass) maps to 400 and
    an unknown source chat to 404. Responds 201 with the new chat
    record.
    """
    import ralphman.chat_api as chat_api
    chat_id = unquote(path[len("/api/chats/"):-len("/branch")])
    try:
        body = json.loads(handler._read_body() or b"{}")
        at_seq = body.get("atSeq")
        if isinstance(at_seq, bool) or not isinstance(at_seq, int):
            raise ValueError("atSeq must be an integer.")
        chat = chat_api.branch_chat(chat_id, at_seq)
        return handler._send_json(chat, 201)
    except ChatNotFoundError as exc:
        return handler._send_error_json(str(exc), 404)
    except ValueError as exc:
        return handler._send_error_json(str(exc), 400)


def handle_chats_post(handler, path: str, parsed) -> None:
    """Serve POST /api/chats, .../messages, .../stop, .../cancel-watch
    and .../position."""
    import ralphman.chat_api as chat_api
    if path == "/api/chats":
        try:
            body = json.loads(handler._read_body() or b"{}")
            title = body.get("title", "")
            if not isinstance(title, str):
                raise ValueError("Title must be a string.")
            return handler._send_json(chat_api.create_chat(title), 201)
        except ValueError as exc:
            return handler._send_error_json(str(exc), 400)
    if path == "/api/chats/ask-agent":
        return _handle_ask_agent(handler)
    if path.startswith("/api/chats/") and path.endswith("/branch"):
        return _handle_branch_chat(handler, path)
    if path.startswith("/api/chats/") and path.endswith("/archive"):
        chat_id = unquote(path[len("/api/chats/"):-len("/archive")])
        try:
            return handler._send_json(chat_api.archive_chat(chat_id))
        except ChatNotFoundError as exc:
            return handler._send_error_json(str(exc), 404)
        except ValueError as exc:
            return handler._send_error_json(str(exc), 400)
    if path.startswith("/api/chats/") and path.endswith("/unarchive"):
        chat_id = unquote(path[len("/api/chats/"):-len("/unarchive")])
        try:
            return handler._send_json(chat_api.unarchive_chat(chat_id))
        except ChatNotFoundError as exc:
            return handler._send_error_json(str(exc), 404)
        except ValueError as exc:
            return handler._send_error_json(str(exc), 400)
    if path.startswith("/api/chats/") and path.endswith("/do-later"):
        chat_id = unquote(path[len("/api/chats/"):-len("/do-later")])
        try:
            return handler._send_json(chat_api_status.do_later_chat(chat_id))
        except ChatNotFoundError as exc:
            return handler._send_error_json(str(exc), 404)
        except ValueError as exc:
            return handler._send_error_json(str(exc), 400)
    if path.startswith("/api/chats/") and path.endswith("/undolater"):
        chat_id = unquote(path[len("/api/chats/"):-len("/undolater")])
        try:
            return handler._send_json(chat_api_status.undo_later_chat(chat_id))
        except ChatNotFoundError as exc:
            return handler._send_error_json(str(exc), 404)
        except ValueError as exc:
            return handler._send_error_json(str(exc), 400)
    if path.startswith("/api/chats/") and path.endswith("/explain-command"):
        return _handle_explain_command(handler, path)
    if path == "/api/explain-command":
        return handle_explain_command_generic(handler)
    if path.startswith("/api/chats/") and path.endswith("/messages"):
        chat_id = unquote(path[len("/api/chats/"):-len("/messages")])
        try:
            body = json.loads(
                handler._read_body(max_bytes=_messages_body_limit()) or b"{}")
            text = body.get("text", "")
            if not isinstance(text, str):
                raise ValueError("Message must be a string.")
            limit_mb = int(
                chat_api.get_settings().get("chatImageMaxSizeMB", 10))
            attachments = _validate_attachments(
                body.get("attachments"), limit_mb * 1024 * 1024)
            chat = chat_api.send_chat_message(chat_id, text, attachments)
            return handler._send_json(chat, 202)
        except ChatNotFoundError as exc:
            return handler._send_error_json(str(exc), 404)
        except QueueFullError as exc:
            # The queue depth cap would be exceeded: the client shows
            # this message verbatim (the cap lives server-side only).
            return handler._send_error_json(str(exc), 429)
        except chat_api.TurnBusyError as exc:
            return handler._send_error_json(str(exc), 409)
        except ValueError as exc:
            return handler._send_error_json(_body_too_large_error(exc), 400)
    if path.startswith("/api/chats/") and path.endswith("/stop"):
        chat_id = unquote(path[len("/api/chats/"):-len("/stop")])
        try:
            paths.get_chat_store().get_chat(chat_id)
        except ChatNotFoundError as exc:
            return handler._send_error_json(str(exc), 404)
        except ValueError as exc:
            return handler._send_error_json(str(exc), 400)
        # Stop is chat-level — the helper returns True
        # whenever the chat is in a stoppable state (turn running, a
        # watch pending, or the stop flag already set), not only while
        # a turn is running.
        if chat_api.stop_chat_turn(chat_id):
            return handler._send_json({"ok": True, "stopping": True})
        return handler._send_error_json(
            "This chat is not in a stoppable state.", 409)
    if path.startswith("/api/chats/") and path.endswith("/cancel-watch"):
        chat_id = unquote(
            path[len("/api/chats/"):-len("/cancel-watch")])
        try:
            chat = chat_api.cancel_watch(chat_id)
            return handler._send_json(chat)
        except ChatNotFoundError as exc:
            return handler._send_error_json(str(exc), 404)
        except ValueError as exc:
            # No watch is pending: the wait cannot be cancelled.
            return handler._send_error_json(str(exc), 409)
    if path.startswith("/api/chats/") and path.endswith("/position"):
        chat_id = unquote(path[len("/api/chats/"):-len("/position")])
        try:
            body = json.loads(handler._read_body() or b"{}")
            chat = chat_api.reorder_chat(chat_id, body.get("position"))
            return handler._send_json(chat)
        except ChatNotFoundError as exc:
            return handler._send_error_json(str(exc), 404)
        except ValueError as exc:
            return handler._send_error_json(str(exc), 400)


def _handle_explain_command(handler, path: str) -> None:
    """Serve POST /api/chats/<id>/explain-command with ``{"tool_call_id": "<id>"}``.

    Delegates to the route-group helper (``chat_api.explain_command``);
    the error mapping lives there: unknown chat -> 404, unknown or
    non-``run_command`` tool call -> 400, provider failure -> 502 with
    the model's error message. The synchronous model call runs on this
    request thread (see the module docstring in ``explain_command``).
    """
    chat_id = unquote(path[len("/api/chats/"):-len("/explain-command")])
    try:
        body = json.loads(handler._read_body() or b"{}")
        tool_call_id = body.get("tool_call_id")
        if not isinstance(tool_call_id, str) or not tool_call_id.strip():
            raise ValueError("tool_call_id must be a non-empty string.")
        return handler._send_json(chat_api_explain_command.explain_command(
            chat_id, tool_call_id.strip()))
    except chat_api_explain_command.CommandExplanationError as exc:
        return handler._send_error_json(str(exc), exc.status_code)
    except ChatNotFoundError as exc:
        return handler._send_error_json(str(exc), 404)
    except ValueError as exc:
        return handler._send_error_json(str(exc), 400)


def handle_explain_command_generic(handler) -> None:
    """Serve POST /api/explain-command with ``{"command", "result"?}``.

    The generic sibling of the chat-scoped explain route, for the loop
    log surfaces (runs view, subagents dialog) whose events carry the
    command and result text directly. Same one-shot helper, prompt, and
    error conventions: missing/empty command -> 400, provider failure
    -> 502 with the model's error message.
    """
    try:
        body = json.loads(handler._read_body() or b"{}")
        return handler._send_json(
            chat_api_explain_command.explain_command_generic(body))
    except chat_api_explain_command.CommandExplanationError as exc:
        return handler._send_error_json(str(exc), exc.status_code)
    except ValueError as exc:
        return handler._send_error_json(str(exc), 400)


def _handle_queued_delete(handler, path: str) -> None:
    """Serve DELETE /api/chats/<id>/queued/<message_id>."""
    import ralphman.chat_api as chat_api
    chat_id, _, raw_message_id = path[len("/api/chats/"):].partition("/queued/")
    chat_id = unquote(chat_id)
    try:
        message_id = int(raw_message_id)
    except ValueError:
        return handler._send_error_json("Queued message id must be an integer.",
                                        400)
    try:
        if not paths.get_chat_store().delete_queued(chat_id, message_id):
            # Unknown id: nothing matched in the chat's queue.
            return handler._send_error_json(
                "Queued message %d not found." % message_id, 404)
        # Push-driven strip: announce the removal on the chat's own
        # channel so every open strip drops the row in place (best-
        # effort; the delete itself is committed).
        chat_api._publish_queue_event("queue_removed", {
            "chatId": chat_id,
            "id": message_id,
        })
        return handler._send_json({"ok": True})
    except ChatNotFoundError as exc:
        return handler._send_error_json(str(exc), 404)
    except ValueError as exc:
        return handler._send_error_json(str(exc), 400)


def handle_chats_delete(handler, path: str, parsed) -> None:
    """Serve DELETE /api/chats/<id> and .../queued/<message_id>."""
    import ralphman.chat_api as chat_api
    if "/queued/" in path:
        return _handle_queued_delete(handler, path)
    chat_id = unquote(path[len("/api/chats/"):])
    try:
        chat_api.delete_chat(chat_id)
        return handler._send_json({"ok": True})
    except ChatNotFoundError as exc:
        return handler._send_error_json(str(exc), 404)
    except chat_api.TurnBusyError as exc:
        return handler._send_error_json(str(exc), 409)
    except OSError as exc:
        return handler._send_error_json(str(exc), 500)
