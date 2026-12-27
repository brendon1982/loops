#!/usr/bin/env python3
"""Static asset serving helpers for the server.

Extracted from the server monolith: the content-type mapping that
``_serve_static`` consults, and any sibling helpers that belong with
it. Kept module-level and side-effect free so the handler stays a
thin router.
"""

from __future__ import annotations

import os

#: Content types for the asset extensions the UI actually serves;
#: anything else falls back to ``application/octet-stream``.
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
}


def guess_type(path: str) -> str:
    """Return the content type for ``path`` by extension."""
    ext = os.path.splitext(path)[1].lower()
    return CONTENT_TYPES.get(ext, "application/octet-stream")
