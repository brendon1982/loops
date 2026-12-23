"""Small result/envelope helpers shared by the browser tool methods.

Extracted from ``ralphman/browser/tools.py`` (mechanical split to keep
the modules within the file-size limit): the defaults ``BrowserTools``
falls back to (page factory, clock) plus the result-building helpers
every tool method uses. Behavior is identical to the pre-split code;
the helpers are re-exported through ``tools.py`` so existing imports
keep working.
"""

from __future__ import annotations

import logging
from typing import Any

from ralphman.browser.session import LeaseExpiredError
from ralphman.browser.types import (
    ToolResult,
    browser_unhealthy_error,
    lease_expired_error,
)

logger = logging.getLogger(__name__)


def default_page_factory(context: Any) -> Any:
    """Open a new page on the lease's context."""
    return context.new_page()


def default_clock() -> Any:
    """Real wall clock; tests inject the shared ``FakeClock`` seam."""
    from shared.clock import RealClock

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


__all__ = [
    "default_clock",
    "default_page_factory",
    "expired_result",
    "serialize_result",
    "timeout_ms",
    "unhealthy_result",
]
