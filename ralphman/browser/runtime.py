"""The process-wide browser runtime: shared pool, session manager, and teardown.

One :class:`~ralphman.browser.pool.BrowserPool` and one
:class:`~ralphman.browser.session.SessionManager` are shared by every
session in the process, built lazily on first use. Per-session
:class:`~ralphman.browser.tools.BrowserTools` instances are cached so
lease state lives in one place per session id.

Extracted from the tools module so the tool implementations and the
process lifecycle stay separate concerns.
"""

from __future__ import annotations

import logging
from typing import Optional

logger = logging.getLogger(__name__)

_shared_pool = None
_shared_manager = None
_shared_instances: dict = {}


def default_tools(session_id: str = "browser"):
    """The shared :class:`~ralphman.browser.tools.BrowserTools` for ``session_id``.

    Every call for one ``session_id`` shares the process-wide session
    manager (and thus one :class:`~ralphman.browser.pool.BrowserPool`),
    built lazily on first use; per-session tool instances are cached so
    the lease lookup state lives in one place. ``session_id`` is the
    opaque identity the host engine mapped from its own stable id (see
    the identity contract in ``docs/browser-automation.md``).
    """
    from ralphman.browser.tools import BrowserTools

    global _shared_pool, _shared_manager
    if _shared_pool is None:
        from ralphman.browser.pool import BrowserPool
        _shared_pool = BrowserPool()
    if _shared_manager is None:
        from ralphman.browser.session import SessionManager
        _shared_manager = SessionManager(_shared_pool)
    instance = _shared_instances.get(session_id)
    if instance is None:
        instance = BrowserTools(_shared_manager, session_id)
        _shared_instances[session_id] = instance
    return instance


def shutdown_browser() -> None:
    """Tear down the shared browser state at server shutdown.

    Releases every live lease (closing each context), stops the shared
    pool, and clears the cached instances so a later use builds fresh
    state. Idempotent; failures are logged at debug (shutdown must
    never raise).
    """
    global _shared_pool, _shared_manager
    manager, pool = _shared_manager, _shared_pool
    _shared_manager = None
    _shared_pool = None
    _shared_instances.clear()
    if manager is not None:
        for session_id in list(manager.active_chats()):
            try:
                manager.release(session_id)
            except Exception:
                logger.debug(
                    "releasing browser lease %s during shutdown failed",
                    session_id, exc_info=True)
    if pool is not None:
        try:
            pool.shutdown()
        except Exception:
            logger.debug("browser pool shutdown failed", exc_info=True)
