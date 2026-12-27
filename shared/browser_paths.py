"""Shared resolver for the browser tool artifact root.

ONE home for the location ``browser_screenshot`` writes PNGs to and
``read_image`` exempts from its workspace-escape guard: the OS temp
directory (``tempfile.gettempdir()``), never the data dir. Two sides
must agree exactly or the guard rejects a legitimate screenshot path
(a real production failure): ``ralphman/browser/artifacts.py`` builds
its default base here, and ``tools/file_tools/read_image.py`` builds its exempt
root here.

Location rationale: both consumers import ``shared`` freely and
neither tree may import the other, so ``shared/`` is the only place
both can reach without a circular dependency. The module stays pure
-- no ``paths`` dependency, no I/O -- so a stale or wrongly-bound
``paths`` module object (the ``paths`` / ``ralphman.paths`` twin-
module trap) can never move the artifact root away from the capture
root.

Cleanup: the session layer (``ralphman.browser.session``)
deletes a lease's per-lease directory when the lease ends -- release,
TTL reaping, and lapsed-lease discard all funnel through one
best-effort hook (``ralphman/browser/artifact_cleanup.py``); a failed
deletion is logged and never changes the release/reap outcome.
Whether the temp root itself ever needs a sweeper for dirs left by
crashed processes remains an open follow-up decision, out of scope
for this resolver.
"""

from __future__ import annotations

import os
import tempfile

__all__ = ["browser_artifact_base"]

#: Directory name (under the OS temp dir) that holds browser artifacts.
ARTIFACT_ROOT_NAME = "browser-artifacts"


def browser_artifact_base() -> str:
    """The artifact root: ``<tempfile.gettempdir()>/browser-artifacts``.

    Pure path arithmetic; the directory itself is created on demand by
    the capture path (``lease_artifact_dir``), not here.
    """
    return os.path.join(tempfile.gettempdir(), ARTIFACT_ROOT_NAME)
