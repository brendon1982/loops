"""Artifact storage for browser tool outputs (screenshots, dumps).

Artifacts are PNG captures (or future per-lease exports) written under
a per-lease directory so one session's files can never collide with
another's, and so teardown or reaping can locate everything a lease
produced.

Layout
------
``<base>/<lease_id>/<name>.png`` -- the base directory is a sandboxed
location (never a real-data path baked into tests); callers inject it
via :class:`BrowserTools` ``artifact_base`` or the module default.

The default base resolves lazily through :mod:`ralphman.paths` when the
tools are constructed, so a sandboxed ``APP_DIR`` in tests is honoured
without any patching here.
"""

from __future__ import annotations

import logging
import os
import re
from typing import Optional

logger = logging.getLogger(__name__)

__all__ = [
    "default_artifact_base",
    "lease_artifact_dir",
    "sanitize_lease_id",
    "capture_screenshot",
    "artifact_size",
]

#: Directory name (under the data dir) that holds browser artifacts.
_ARTIFACT_ROOT_NAME = "browser-artifacts"

#: Lease ids are opaque hex tokens in production, but the sanitizer keeps
#: arbitrary ids (fakes, replays) from escaping the artifact root.
_UNSAFE_ID = re.compile(r"[^A-Za-z0-9_.-]+")


def sanitize_lease_id(lease_id: str) -> str:
    """Return ``lease_id`` reduced to characters safe for a path segment."""
    cleaned = _UNSAFE_ID.sub("_", str(lease_id)).strip("._-")
    return cleaned or "lease"


def default_artifact_base() -> str:
    """Sandboxed default base: ``<APP_DIR>/data/browser-artifacts``.

    Resolved lazily so tests that rebind ``paths.APP_DIR`` (via the
    paths-snapshot convention) get a temp-dir-backed base.
    """
    from ralphman import paths

    return os.path.join(paths.DATA_DIR, _ARTIFACT_ROOT_NAME)


_CAPTURE_SEQ = {"n": 0}


def _capture_seq() -> int:
    """Monotonic per-process counter for screenshot file names."""
    _CAPTURE_SEQ["n"] += 1
    return _CAPTURE_SEQ["n"]


def capture_screenshot(
    page: object,
    base: str,
    lease_id: str,
    *,
    full_page: bool = False,
    selector: Optional[str] = None,
) -> str:
    """Write a PNG capture of ``page`` under the lease's artifact dir.

    Returns the file path. ``selector`` narrows the capture to that
    element; ``full_page`` captures the whole scrollable page.
    Capturing is the caller's job to guard (the caller runs it inside
    the tool envelope); this function only does the I/O.
    """
    directory = lease_artifact_dir(base, lease_id)
    path = os.path.join(directory, "screenshot-%d.png" % _capture_seq())
    kwargs = {}
    if full_page:
        kwargs["full_page"] = True
    if selector is not None:
        page.locator(selector).first.screenshot(path=path, **kwargs)
    else:
        page.screenshot(path=path, **kwargs)
    return path


def artifact_size(path: str) -> Optional[int]:
    """Size of an artifact file in bytes; ``None`` when unreadable."""
    try:
        return os.path.getsize(path)
    except OSError:
        logger.debug("could not stat artifact %s", path, exc_info=True)
        return None


def lease_artifact_dir(base: str, lease_id: str) -> str:
    """Per-lease artifact directory under ``base``; created on demand.

    The path is returned even when creation fails (logged at debug per
    the failure-logging discipline) so callers can still report where
    the capture was supposed to go; the write itself then fails with a
    normal OSError, which the envelope layer turns into a failed call.
    """
    path = os.path.join(base, sanitize_lease_id(lease_id))
    try:
        os.makedirs(path, exist_ok=True)
    except OSError:
        logger.debug(
            "could not create artifact directory %s", path, exc_info=True
        )
    return path
