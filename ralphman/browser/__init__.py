"""Playwright-backed browser tools for RalphMan.

The package gives the agent a bounded browser surface: a chat acquires a
time-limited *lease* on a browser context (via ``browser_navigate``),
drives it with the interaction tools (click, type, press_key, evaluate,
screenshot), and either releases it explicitly or lets the TTL lapse.

Module layout
-------------
* :mod:`ralphman.browser.types` — the data contracts: :class:`BrowserLease`,
  the uniform :class:`ToolResult` envelope, and the prescribed expired-lease
  and pool-exhaustion error constructors;
* :mod:`ralphman.browser.tools` — the eight tool signatures and their
  contracts (implementations land with the session work);
* :mod:`ralphman.browser.pool` — a bounded pool of warm headless
  Chromium processes with idle reaping;
* :mod:`ralphman.browser.session` — the session/lease manager: chat-owned
  leases with a sliding TTL, fresh per-lease contexts, and a clock-driven
  reaper.

Every tool returns a :class:`~ralphman.browser.types.ToolResult` that
always carries the ``lease_id`` and ``ttl_remaining_seconds`` so the
agent knows which session a result belongs to and how long it has left.

The tool implementations and the session/context layer still land
later; the process pool is available independently.
"""

from ralphman.browser.pool import (
    DEFAULT_ACQUIRE_TIMEOUT_SECONDS,
    DEFAULT_IDLE_TTL_SECONDS,
    DEFAULT_MAX_SIZE,
    BrowserPool,
    PoolExhausted,
)
from ralphman.browser.session import (
    LeaseExpiredError,
    LeaseOwnershipError,
    SessionManager,
)
from ralphman.browser.tools import (
    browser_click,
    browser_evaluate,
    browser_navigate,
    browser_press_key,
    browser_release,
    browser_screenshot,
    browser_status,
    browser_type,
)
from ralphman.browser.types import (
    DEFAULT_LEASE_TTL_SECONDS,
    LEASE_EXPIRED_ERROR,
    BrowserLease,
    ToolResult,
    lease_expired_error,
    pool_exhausted_error,
)

__all__ = [
    # contracts
    "BrowserLease",
    "ToolResult",
    "DEFAULT_LEASE_TTL_SECONDS",
    "LEASE_EXPIRED_ERROR",
    "lease_expired_error",
    "pool_exhausted_error",
    # process pool
    "BrowserPool",
    "PoolExhausted",
    "DEFAULT_MAX_SIZE",
    "DEFAULT_IDLE_TTL_SECONDS",
    "DEFAULT_ACQUIRE_TIMEOUT_SECONDS",
    # session manager
    "SessionManager",
    "LeaseExpiredError",
    "LeaseOwnershipError",
    # tools
    "browser_navigate",
    "browser_click",
    "browser_type",
    "browser_press_key",
    "browser_evaluate",
    "browser_screenshot",
    "browser_release",
    "browser_status",
]
