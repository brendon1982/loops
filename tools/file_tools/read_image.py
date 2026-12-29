"""The ``read_image`` tool: read an image file for model inspection.

The slot is gated by provider capability (the tool list includes it only
when the provider accepts images in tool-result content — see
``shared.provider_capabilities.ProviderCapabilities.tool_result_images``).
The implementation returns a short text summary in ``result`` plus the
image payload (base64) in the ``images`` channel of ``ToolOutcome``.

The file guard (workspace-escape check with the browser-artifacts
exemption, is-file, image mime, size cap, read) lives in
:mod:`tools.file_tools.read_image_guard` — the same guard the image
routes use, so the tool and the routes reject inputs identically.
"""

from __future__ import annotations

import base64
import logging
from pathlib import Path

from tools.file_tools.read_image_guard import read_image_guard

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
    verdict = read_image_guard(path, workspace, max_image_size)
    if not verdict.get("ok"):
        return "error: " + verdict["message"], None
    target = verdict["target"]
    mime = verdict["mime"]
    size = verdict["size"]
    data = base64.b64encode(verdict["data"]).decode("ascii")
    payload = {"name": target.name, "mime": mime, "data": data}
    result = (f"path: {path}\nmime: {mime}\nsize: {size} bytes\n"
              f"(image attached)")
    return result, [payload]
