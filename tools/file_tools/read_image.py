"""The ``read_image`` tool: read an image file for model inspection.

The slot is gated by provider capability (the tool list includes it only
when the provider accepts images in tool-result content — see
``shared.provider_capabilities.ProviderCapabilities.tool_result_images``).
The implementation returns a short text summary in ``result`` plus the
image payload (base64) in the ``images`` channel of ``ToolOutcome``.
"""

from __future__ import annotations

import base64
import logging
import mimetypes
import os
from pathlib import Path

logger = logging.getLogger(__name__)

TOOL_NAME = "read_image"

TOOL_SPEC = {
    "type": "function",
    "short_description": "read an image file so the model can see it",
    "function": {
        "name": TOOL_NAME,
        "description": (
            "Read an image file (PNG, JPEG, GIF, or WebP) and return it "
            "so the model can see its contents. Use this instead of "
            "read_file for image files — read_file returns raw bytes, "
            "which cannot be inspected."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Path to the image file, relative to "
                                   "the workspace or absolute.",
                },
            },
            "required": ["path"],
        },
    },
}

#: Default cap for one image (bytes); the settings screen's tool-limits
#: section flows the configured ``readImageMaxSizeMB`` through
#: ``tools.core.make_execute_tool`` like the other limits.
DEFAULT_MAX_IMAGE_SIZE = 10 * 1024 * 1024  # 10 MB

#: Extensions accepted without consulting mimetypes. The mime type in
#: the payload is the mimetypes guess, with this map as the authority
#: for the common image formats (mimetypes can miss extensions not
#: registered on the host).
_IMAGE_MIMES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
}


def _image_mime(path: Path) -> str | None:
    """The image mime type for `path`, or ``None`` if it is not an image."""
    mime = _IMAGE_MIMES.get(path.suffix.lower())
    if mime:
        return mime
    guessed, _ = mimetypes.guess_type(path.name)
    if guessed and guessed.startswith("image/"):
        return guessed
    return None


def _extra_image_roots() -> list:
    """Extra directories allowed outside the workspace, or ``[]``.

    The browser automation artifacts root is exempt so an agent can
    ``read_image`` a screenshot path returned by ``browser_screenshot``
    (those live under the OS temp directory, not the workspace). The
    root comes from the shared resolver -- the same one the capture
    side uses for its default base -- so the exemption can never
    drift from where screenshots actually land.
    """
    try:
        from shared.browser_paths import browser_artifact_base
        root = browser_artifact_base()
    except Exception:  # noqa: BLE001 - logged; no exemption is the fallback
        logger.debug("could not resolve browser artifact root",
                     exc_info=True)
        return []
    # realpath: match the resolved (long-path) form the caller uses, so
    # 8.3 short paths in the temp root do not defeat the exemption.
    return [os.path.realpath(root)]


def read_image(path: str, workspace: Path,
               max_image_size: int = DEFAULT_MAX_IMAGE_SIZE) -> tuple:
    """Read the image at `path` under `workspace`; return ``(result, images)``.

    ``result`` is a short model-visible summary (path, mime, size) and
    ``images`` is the image payload list — a one-element list of
    ``{"name", "mime", "data"}`` dicts (``data`` is base64) on success,
    ``None`` on any error. A non-image, missing file, or an over-limit
    file produces a clear error ``result`` and no image.

    ``max_image_size`` caps the file size in bytes; the flow flows the
    configured ``readImageMaxSizeMB`` setting through
    ``tools.core.make_execute_tool``.
    """
    if not path or not path.strip():
        return "error: path must not be empty", None
    if max_image_size < 1:
        return "error: max_image_size must be at least 1 byte", None

    target = (workspace / path).resolve()
    try:
        target.relative_to(workspace.resolve())
    except ValueError:
        allowed = any(
            target.is_relative_to(Path(extra))
            for extra in _extra_image_roots())
        if not allowed:
            return f"error: path escapes the workspace: {path}", None
    if not target.is_file():
        return f"error: no such file: {path}", None

    mime = _image_mime(target)
    if mime is None:
        return (f"error: {path} is not an image file "
                f"({target.suffix or 'no extension'} is not a supported "
                f"image type); use read_file for non-image files", None)

    try:
        size = target.stat().st_size
    except OSError as exc:
        return f"error: could not stat {path}: {exc}", None
    if size > max_image_size:
        limit_mb = max_image_size / (1024 * 1024)
        return (f"error: {path} is {size} bytes, which exceeds the "
                f"read_image limit ({limit_mb:g} MB); the file is too "
                f"large to return as an image", None)

    try:
        raw = target.read_bytes()
    except OSError as exc:
        return f"error: could not read {path}: {exc}", None

    data = base64.b64encode(raw).decode("ascii")
    payload = {"name": target.name, "mime": mime, "data": data}
    result = (f"path: {path}\nmime: {mime}\nsize: {size} bytes\n"
              f"(image attached)")
    return result, [payload]
