"""HTTP helpers for the image routes: guarded image bytes by path.

Two routes serve one guarded read:

* ``GET /api/chat-image?path=<path>`` — the workspace-agnostic variant
  for the loop log surfaces (the Logs view and the subagents dialog),
  which have no chat id: the path resolves against the server's own
  workspace root (``paths.ROOT_DIR``), exactly the root the loop ran
  its tools against.
* ``GET /api/chats/<id>/image?path=<path>`` — the chat-scoped variant
  for the chat view's read_image fallback: the path resolves against
  the chat's ``scoped_root`` when that scope holds (re-read here, the
  same freshness pattern as the turn engine's scope resolution), else
  the server default.

Both routes run the EXACT guard the ``read_image`` tool uses
(:mod:`tools.file_tools.read_image_guard`): workspace-escape check with
the browser-artifacts exemption, image-only mime, size cap. They are
not a general file server — non-image paths are refused by the same
check that refuses them to the tool.

Status conventions: a missing path parameter or any guard refusal
(empty path, escape, non-image, oversize) is a 400 with the guard's
message; a missing/unreadable file is a 404 (best-effort: the file may
have been deleted since the event was recorded — the client shows a
"file no longer available" state, never a crash); success returns the
raw bytes with the image mime. Unknown chat ids 404 like every other
chat-scoped route.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from urllib.parse import parse_qs, unquote

from ralphman.chats import ChatNotFoundError

logger = logging.getLogger("ralphman.chat-api")

#: Status for a guard refusal that is a request-shape problem (bad
#: path parameter, escape, non-image, oversize).
GUARD_ERROR_STATUS = 400

#: Status for a guard verdict whose code says the file simply is not
#: there to read anymore (missing/unreadable).
MISSING_STATUS = 404

# The guard codes that mean "the file is gone" (404); every other
# refusal code is a request-shape problem (400).
_MISSING_CODES = frozenset({"missing", "unreadable"})


def resolve_server_workspace() -> Path:
    """The server's own workspace root (attribute read: tests sandbox it)."""
    import ralphman.paths as paths
    return Path(paths.ROOT_DIR)


def resolve_chat_workspace(chat_id: str) -> Path:
    """The chat's effective workspace root for image resolution.

    Mirrors the turn engine's per-turn scope resolution
    (``chat_engine.scope._resolve_turn_workspace``): the chat's
    ``scoped_root`` when it is set and the directory still exists,
    else the server default. A stale or moved scope degrades to the
    default with a debug log — the route must never crash on a
    deleted directory.
    """
    import ralphman.paths as paths
    default = Path(paths.ROOT_DIR)
    try:
        store = paths.get_chat_store()
        scoped = store.get_scoped_root(chat_id)
    except Exception:  # noqa: BLE001 - logged; the default is the fallback
        logger.debug("could not resolve chat scope for %s", chat_id,
                     exc_info=True)
        return default
    if not scoped or not isinstance(scoped, str):
        return default
    if not os.path.isdir(scoped):
        logger.debug("chat %s scoped root %r no longer exists; using "
                     "the server default", chat_id, scoped)
        return default
    return Path(scoped)


def serve_image(workspace: Path, path: str, max_image_size: int = None):
    """Guarded image read; returns ``(status, body_or_bytes, mime)``.

    ``body_or_bytes`` is the raw file bytes on success (the route
    sends them with ``mime``), or the error message string on failure
    (the route sends it as JSON with ``status``). ``max_image_size``
    defaults to the shared guard's cap (the tool's 10 MB default); the
    routes pass the configured ``readImageMaxSizeMB``.
    """
    import tools.file_tools.read_image_guard as guard

    verdict = guard.read_image_guard(path, workspace, max_image_size)
    if verdict.get("ok"):
        return 200, verdict["data"], verdict["mime"]
    status = (MISSING_STATUS if verdict["code"] in _MISSING_CODES
              else GUARD_ERROR_STATUS)
    # Best-effort visibility: a refused read is a client-visible event
    # (stale link, tampered path), worth one debug record with the
    # verdict code — never a crash, never a silent swallow.
    logger.debug("image route refused path=%r code=%s workspace=%s",
                 path, verdict["code"], workspace)
    return status, verdict["message"], None


def _send_image_response(handler, status, body_or_bytes, mime) -> None:
    """Send one image route verdict: bytes with the mime, or JSON error."""
    if status == 200:
        handler.send_response(status)
        handler.send_header("Content-Type", mime)
        handler.send_header("Content-Length", str(len(body_or_bytes)))
        handler.send_header("Cache-Control", "no-cache")
        handler.end_headers()
        handler.wfile.write(body_or_bytes)
        return
    handler._send_error_json(body_or_bytes, status)


def _image_max_size() -> int:
    """The configured read_image size cap in bytes (lazy: settings)."""
    import ralphman.chat_api as chat_api
    limit_mb = int(chat_api.get_settings().get("readImageMaxSizeMB", 10))
    return limit_mb * 1024 * 1024


def handle_image_get(handler, path: str, parsed) -> None:
    """Serve GET /api/chat-image and GET /api/chats/<id>/image.

    Both shapes resolve one guarded image read (:func:`serve_image`):
    the workspace-agnostic
    variant resolves against the server's own workspace root (the loop
    log surfaces carry no chat id), the chat-scoped variant against
    the chat's effective scope (falling back to the server default —
    the same resolution the turn engine performs). An unknown chat id
    404s first, like every other chat-scoped route.
    """
    params = parse_qs(parsed.query)
    raw_path = params.get("path", [None])[0]
    if raw_path is None:
        return handler._send_error_json("Missing path parameter.", 400)
    if path == "/api/chat-image":
        workspace = resolve_server_workspace()
    else:
        chat_id = unquote(path[len("/api/chats/"):-len("/image")])
        try:
            import ralphman.paths as paths
            paths.get_chat_store().get_chat(chat_id)
        except ChatNotFoundError as exc:
            return handler._send_error_json(str(exc), 404)
        except ValueError as exc:
            return handler._send_error_json(str(exc), 400)
        workspace = resolve_chat_workspace(chat_id)
    status, body_or_bytes, mime = serve_image(
        workspace, raw_path, max_image_size=_image_max_size())
    return _send_image_response(handler, status, body_or_bytes, mime)


