"""The shared read_image file guard: path resolution + verdict checks.

One guard, two consumers. The ``read_image`` tool
(:mod:`tools.file_tools.read_image`) and the image routes
(``chat_api.image_file`` — ``GET /api/chat-image`` and
``GET /api/chats/<id>/image``) both resolve a caller-supplied path
against a workspace root and must reject the same inputs the same way:
workspace escapes (with the browser-artifacts exemption), missing
files, non-image extensions, and over-limit sizes. This module holds
that logic so the two consumers cannot drift.

The verdict is structured (code + message), NOT a pre-rendered string:
the tool formats ``error: <message>`` result text from it, the routes
map the code to an HTTP status. Keeping the rendering at the consumer
is what lets one check serve both shapes.

Plain module (no package deps beyond ``shared.browser_paths`` and the
stdlib), importable from both the ``tools/`` tree and the ``ralphman``
package.
"""

from __future__ import annotations

import logging
import mimetypes
import os
from pathlib import Path

logger = logging.getLogger(__name__)

#: Extensions accepted without consulting mimetypes. The mime type in
#: the payload is the mimetypes guess, with this map as the authority
#: for the common image formats (mimetypes can miss extensions not
#: registered on the host).
IMAGE_MIMES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
}


def image_mime(path: Path) -> str | None:
    """The image mime type for `path`, or ``None`` if it is not an image."""
    mime = IMAGE_MIMES.get(path.suffix.lower())
    if mime:
        return mime
    guessed, _ = mimetypes.guess_type(path.name)
    if guessed and guessed.startswith("image/"):
        return guessed
    return None


def extra_image_roots() -> list:
    """Extra directories allowed outside the workspace, or ``[]``.

    The browser automation artifacts root is exempt so an agent can
    ``read_image`` a screenshot path returned by ``browser_screenshot``
    (those live under the OS temp directory, not the workspace). The
    root comes from the shared resolver -- the same one the capture
    side uses for its default base -- so the exemption can never
    drift from where screenshots actually land.
    """
    try:
        from ralphman.shared.browser_paths import browser_artifact_base
        root = browser_artifact_base()
    except Exception:  # noqa: BLE001 - logged; no exemption is the fallback
        logger.debug("could not resolve browser artifact root",
                     exc_info=True)
        return []
    # realpath: match the resolved (long-path) form the caller uses, so
    # 8.3 short paths in the temp root do not defeat the exemption.
    return [os.path.realpath(root)]


def read_image_guard(path: str, workspace: Path,
                     max_image_size: int = None) -> dict:
    """Resolve `path` against `workspace` and check every guard rule.

    Returns ``{"ok": True, "target": Path, "mime": str, "size": int}``
    when the file is a readable image within the size cap; otherwise
    ``{"ok": False, "code": str, "message": str}`` where ``code`` is
    one of:

    * ``"empty_path"`` — the path argument is missing or blank;
    * ``"bad_limit"`` — ``max_image_size`` is not a positive integer;
    * ``"escape"`` — the resolved target is outside the workspace and
      not covered by :func:`extra_image_roots`;
    * ``"missing"`` — the target does not exist or is not a regular
      file (the route maps this to 404);
    * ``"not_image"`` — the extension/mime check failed;
    * ``"unreadable"`` — stat or read failed for a filesystem reason
      (the route maps this to 404 as well);
    * ``"too_large"`` — the file exceeds ``max_image_size`` bytes.

    The message is a plain sentence fragment; consumers render it
    (the tool prefixes ``error: ``, the routes return it as the JSON
    error). ``max_image_size`` defaults to
    :data:`~tools.file_tools.read_image.DEFAULT_MAX_IMAGE_SIZE` via a
    local constant to avoid an import cycle.
    """
    if max_image_size is None:
        max_image_size = 10 * 1024 * 1024  # 10 MB, the tool default
    if not path or not path.strip():
        return {"ok": False, "code": "empty_path",
                "message": "path must not be empty"}
    if max_image_size < 1:
        return {"ok": False, "code": "bad_limit",
                "message": "max_image_size must be at least 1 byte"}

    workspace = Path(workspace)
    target = (workspace / path).resolve()
    try:
        target.relative_to(workspace.resolve())
    except ValueError:
        allowed = any(
            target.is_relative_to(Path(extra))
            for extra in extra_image_roots())
        if not allowed:
            return {"ok": False, "code": "escape",
                    "message": "path escapes the workspace: %s" % path}
    if not target.is_file():
        return {"ok": False, "code": "missing",
                "message": "no such file: %s" % path}

    mime = image_mime(target)
    if mime is None:
        return {"ok": False, "code": "not_image",
                "message": ("%s is not an image file (%s is not a "
                            "supported image type); use read_file for "
                            "non-image files"
                            % (path, target.suffix or "no extension"))}

    try:
        size = target.stat().st_size
    except OSError as exc:
        return {"ok": False, "code": "unreadable",
                "message": "could not stat %s: %s" % (path, exc)}
    if size > max_image_size:
        limit_mb = max_image_size / (1024 * 1024)
        return {"ok": False, "code": "too_large",
                "message": ("%s is %d bytes, which exceeds the "
                            "read_image limit (%g MB); the file is too "
                            "large to return as an image"
                            % (path, size, limit_mb))}

    try:
        raw = target.read_bytes()
    except OSError as exc:
        return {"ok": False, "code": "unreadable",
                "message": "could not read %s: %s" % (path, exc)}
    return {"ok": True, "target": target, "mime": mime, "size": size,
            "data": raw}
