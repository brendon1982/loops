"""The process-wide browser runtime: shared pool, session manager, teardown.

One :class:`~ralphman.browser.pool.BrowserPool` and one
:class:`~ralphman.browser.session.SessionManager` are shared by every
session in the process, built lazily on first use. Per-session
:class:`~ralphman.browser.tools.BrowserTools` instances are cached so
lease state lives in one place per session id.

Extracted from the tools module so the tool implementations and the
process lifecycle stay separate concerns.

The shared state can also be injected (:func:`install_browser_runtime`)
so host wiring and tests can supply a pool/manager (with a fake clock,
a fake process factory, ...) and share exactly one instance; the
health-facing helpers (:func:`get_browser_health_data`,
:func:`run_browser_maintenance`) read whatever is installed and are
no-ops when nothing has been built yet.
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

    _ensure_shared()
    instance = _shared_instances.get(session_id)
    if instance is None:
        instance = BrowserTools(_shared_manager, session_id)
        _shared_instances[session_id] = instance
    return instance


def install_browser_runtime(pool, manager, *, instances: dict | None = None):
    """Install externally-built shared browser state (host/test seam).

    Replaces whatever the lazy defaults would have built; cached tool
    instances are cleared so they pick up the new manager. Used by the
    scheduler wiring (and tests) so exactly one pool/manager exists in
    the process under whatever seams they were built with.
    """
    global _shared_pool, _shared_manager
    _shared_pool = pool
    _shared_manager = manager
    _shared_instances.clear()
    if instances is not None:
        _shared_instances.update(instances)


def get_shared_pool():
    """The shared pool, built lazily on first call."""
    _ensure_shared()
    return _shared_pool


def get_shared_manager():
    """The shared session manager, built lazily on first call."""
    _ensure_shared()
    return _shared_manager


def get_browser_health_data() -> dict | None:
    """The combined browser health payload, or ``None`` when never built.

    Cheap reads only (pool geometry, lease count, last heal/reap);
    the host maintenance loop publishes this onto the health bus.
    ``degraded`` is true when either side reports the pool unhealthy.
    """
    pool, manager = _shared_pool, _shared_manager
    if pool is None and manager is None:
        return None
    data: dict = {}
    if pool is not None:
        try:
            data = pool.health_payload()
        except Exception:
            logger.debug("browser pool health payload failed",
                         exc_info=True)
    if manager is not None:
        try:
            data.update(manager.health_payload())
        except Exception:
            logger.debug("browser session health payload failed",
                         exc_info=True)
    data["degraded"] = bool(data.get("degraded"))
    return data


def run_browser_maintenance() -> dict:
    """One host-driven maintenance pass: reap leases, reap idle processes.

    The plain tick the host loop (the scheduler's periodic pass)
    drives; time comes from the pool/manager's own clock seam, so
    tests advance a ``FakeClock`` instead of waiting. A no-op (empty
    dict) when no browser state has been built yet.
    """
    pool, manager = _shared_pool, _shared_manager
    if pool is None and manager is None:
        return {}
    result: dict = {}
    if manager is not None:
        result["leases_reaped"] = manager.reap_expired()
    if pool is not None:
        result["idle_reaped"] = pool.reap_idle()
    return result


def _ensure_shared():
    """Build the shared pool and manager if neither exists yet."""
    global _shared_pool, _shared_manager
    if _shared_pool is None:
        from ralphman.browser.pool import BrowserPool
        _shared_pool = BrowserPool()
    if _shared_manager is None:
        from ralphman.browser.session import SessionManager
        from ralphman.browser.artifacts import default_artifact_base

        _shared_manager = SessionManager(
            _shared_pool, artifact_base=default_artifact_base()
        )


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
