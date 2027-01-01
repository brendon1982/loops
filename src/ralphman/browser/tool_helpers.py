"""Small result/envelope helpers shared by the browser tool methods.

Extracted from ``ralphman/browser/tools.py`` (mechanical split to keep
the modules within the file-size limit): the defaults ``BrowserTools``
falls back to (page factory, clock), the result-building helpers every
tool method uses, the page-state resolution the lease-resolving and
action tools share, and :data:`RELEASE_REMINDER` — the reminder line
``navigate`` appends so the agent never forgets that leases are bounded
and explicitly releasable.
"""

from __future__ import annotations

import logging
from typing import Any

from ralphman.browser.connhealth import is_connection_dead_error
from ralphman.browser.session import LeaseExpiredError
from ralphman.browser.types import (
    BrowserLease,
    ToolResult,
    browser_unhealthy_error,
    lease_expired_error,
)

logger = logging.getLogger(__name__)

#: The reminder every navigate response ends with, so the agent never
#: forgets that leases are bounded and explicitly releasable.
RELEASE_REMINDER = "Session lease active. Call browser_release when done, or let the TTL lapse."


def default_page_factory(context: Any) -> Any:
    """Open a new page on the lease's context."""
    return context.new_page()


def default_clock() -> Any:
    """Real wall clock; tests inject the shared ``FakeClock`` seam."""
    from ralphman.shared.clock import RealClock

    return RealClock()


def serialize_result(value: Any) -> str | None:
    """JSON (when possible) or ``str``; ``None`` for JS undefined/null."""
    import json

    if value is None:
        return None
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, default=str)
    except (TypeError, ValueError):
        logger.debug("evaluate result not JSON-serializable; using str", exc_info=True)
        return str(value)


def unhealthy_result(lease_id: str | None) -> ToolResult:
    """Build the prescribed retryable browser-unhealthy envelope."""
    return browser_unhealthy_error(lease_id)


def expired_result(exc: LeaseExpiredError | None) -> ToolResult:
    """Build the prescribed envelope from an expiry (or bare None)."""
    if exc is not None:
        return exc.result
    return lease_expired_error(None)


def timeout_ms(timeout_seconds: float | None) -> float | None:
    if timeout_seconds is None:
        return None
    return max(timeout_seconds, 0.0) * 1000.0


def ensure_page(lease: BrowserLease, page_factory: Any) -> Any:
    """Return the lease's page, opening one through the factory.

    A lease whose context died is, for tool purposes, gone.
    """
    page = getattr(lease, "page", None)
    if page is not None:
        return page
    context = lease.context
    if context is None:
        raise LeaseExpiredError(
            lease.lease_id, lease_expired_error(lease.lease_id)
        )
    page = page_factory(context)
    lease.page = page
    return page


def action_envelope(
    session: Any,
    chat_id: str,
    lease: BrowserLease,
    exc: Exception,
) -> ToolResult:
    """The failure envelope for one failed action on ``lease``.

    Connection-dead errors get the prescribed retryable envelope;
    everything else becomes ``ok=False`` with the exception text.
    """
    if is_connection_dead_error(exc):
        # Connection-dead family: the retryable envelope,
        # never a raw Playwright traceback.
        logger.warning(
            "browser connection died during action on lease %s",
            lease.lease_id, exc_info=True,
        )
        return unhealthy_result(lease.lease_id)
    logger.warning(
        "browser action failed for lease %s", lease.lease_id,
        exc_info=True,
    )
    return ToolResult(
        ok=False,
        content="browser action failed: %s" % exc,
        lease_id=lease.lease_id,
        ttl_remaining_seconds=session.ttl_remaining(chat_id),
        error="browser action failed: %s" % exc,
    )


__all__ = [
    "RELEASE_REMINDER",
    "action_envelope",
    "default_clock",
    "default_page_factory",
    "ensure_page",
    "expired_result",
    "serialize_result",
    "timeout_ms",
    "unhealthy_result",
]
