"""Best-effort deletion of a lease's artifact directory at teardown.

One shared helper so every lease-teardown path -- explicit release,
the TTL reaper, and the lapsed-lease discard inside ``acquire`` --
deletes exactly the ending lease's directory under the artifact
base. Failure semantics are part of the contract: cleanup never
changes the release/reap outcome (no exception escapes; ``shutil``
also swallows per-file removal races), and a failed removal is
logged at debug with the lease id.

The artifact root itself and every sibling lease directory are left
untouched; only ``<base>/<sanitized lease id>/`` is removed, and a
missing directory is a quiet success.
"""

from __future__ import annotations

import logging
import shutil

from ralphman.browser.artifacts import lease_artifact_dir

logger = logging.getLogger(__name__)

__all__ = ["remove_lease_artifacts"]


def remove_lease_artifacts(artifact_base: str, lease_id: str) -> None:
    """Delete the lease's artifact directory; never raise.

    ``shutil.rmtree`` runs with ``ignore_errors=True`` so transient
    file-level failures (a locked PNG, a removal race) cannot escape;
    anything the wrapper itself trips over is logged at debug and
    swallowed -- callers (the session teardown path) must keep their
    release/reap outcome regardless.
    """
    directory = lease_artifact_dir(artifact_base, lease_id)
    try:
        shutil.rmtree(directory, ignore_errors=True)
    except Exception:
        logger.debug(
            "artifact cleanup for lease %s failed", lease_id, exc_info=True
        )
