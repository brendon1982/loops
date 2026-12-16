"""Data contracts for the Playwright-backed browser tools.

This module holds the shared vocabulary the browser tool surface speaks:

* :class:`BrowserLease` — the record that ties an owning chat/session to
  a browser context (and, later, a page) for a bounded window of time;
* :class:`ToolResult` — the envelope EVERY browser tool returns, so the
  agent always sees the same response shape;
* the two prescribed error constructors: expired lease and pool
  exhaustion.

Design decisions encoded in the envelope (TTL on every response)
----------------------------------------------------------------
1. Every successful tool call carries the ``lease_id`` it acted under,
   so the agent can always tell which session a result belongs to.
2. Every successful tool call carries ``ttl_remaining_seconds`` — the
   remaining life of the lease at the moment the response was built.
   Freshness is communicated with every reply, not only on status
   queries, so the agent never has to guess whether its session is
   about to expire.
3. Errors are delivered INSIDE the envelope, not by raising through
   the tool boundary: a failed call still returns a ``ToolResult`` with
   ``ok=False``, a human-readable ``error`` message, and a
   ``retryable`` flag telling the agent whether retrying can help.
4. Because the envelope is uniform, a single tool-invocation wrapper
   can log, size-limit, or annotate every browser result the same way.

Nothing in this module touches the network, the filesystem, or Playwright;
these are pure data contracts.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

__all__ = [
    "BrowserLease",
    "ToolResult",
    "DEFAULT_LEASE_TTL_SECONDS",
    "LEASE_EXPIRED_ERROR",
    "BROWSER_UNHEALTHY_ERROR",
    "browser_unhealthy_error",
    "lease_expired_error",
    "pool_exhausted_error",
]

#: Default lease lifetime in seconds. A lease that is not exercised
#: within this window is considered expired; the owning chat must call
#: ``browser_navigate`` again to start a new session.
DEFAULT_LEASE_TTL_SECONDS = 300.0

#: The prescribed remedy text for an expired lease. The exact wording is
#: part of the contract: the agent is told to start a new session via
#: ``browser_navigate`` rather than trying to resurrect the old one.
LEASE_EXPIRED_ERROR = (
    "lease expired — call browser_navigate to start a new session"
)

#: The prescribed remedy text for a dead browser connection (the
#: shared driver or a pooled process died under an in-flight call).
#: The exact wording is part of the contract: the pool heals itself on
#: the next acquire, so the agent is told the failure is transient and
#: the call can be retried — never shown a raw Playwright traceback.
BROWSER_UNHEALTHY_ERROR = (
    "browser pool unhealthy — connection closed; the pool is healing, "
    "retry shortly"
)


@dataclass
class BrowserLease:
    """A bounded claim on a browser context for one chat/session.

    A lease is created when a session starts (on ``browser_navigate``)
    and lives until either the TTL elapses or the agent explicitly
    releases it. Handles are opaque at this stage: the concrete
    Playwright objects arrive with the session-management work and the
    tool implementations that follow.
    """

    lease_id: str
    """Opaque identifier the agent quotes back on every tool call."""

    chat_id: Optional[str] = None
    """The chat that owns the lease, when the browser is chat-bound."""

    session_id: Optional[str] = None
    """The chat/session identifier the lease was created under."""

    created_at: float = 0.0
    """Wall-clock seconds since the epoch when the lease was created."""

    ttl_seconds: float = DEFAULT_LEASE_TTL_SECONDS
    """How long the lease lives before it expires without activity."""

    expires_at: float = 0.0
    """Wall-clock seconds since the epoch when the lease expires."""

    context: Any = None
    """Opaque handle to the browser context (Playwright later)."""

    page: Any = None
    """Opaque handle to the active page/tab (Playwright later)."""

    extra: dict = field(default_factory=dict)
    """Scratch space for bookkeeping the session layer needs."""


@dataclass
class ToolResult:
    """The envelope EVERY browser tool returns.

    Attributes
    ----------
    ok:
        True when the call succeeded, False when it failed. Errors are
        reported through this field (plus ``error``), never by raising
        through the tool boundary.
    content:
        The text content shown to the agent (e.g. an accessibility-tree
        state summary, a screenshot caption, a confirmation line).
    lease_id:
        The lease the call acted under; ``None`` only for calls that
        never reached a session (and for errors that precede lease
        resolution).
    ttl_remaining_seconds:
        The remaining life of the lease when the response was built.
        ``None`` when there is no live lease.
    error:
        Human-readable failure message; ``None`` on success. Error text
        for expired leases and pool exhaustion is prescribed (see the
        error constructors in this module).
    retryable:
        True when retrying the same call can plausibly succeed (e.g.
        pool exhaustion). Expired-lease errors are NOT retryable as-is:
        the remedy is a new ``browser_navigate``, which the error text
        prescribes.
    """

    ok: bool
    content: str
    lease_id: Optional[str] = None
    ttl_remaining_seconds: Optional[float] = None
    error: Optional[str] = None
    retryable: bool = False
    data: Any = None
    """Structured payload (e.g. screenshot bytes metadata), if any."""


def lease_expired_error(lease_id: Optional[str] = None) -> ToolResult:
    """Build the prescribed expired-lease failure envelope.

    The message is the fixed contract string (:data:`LEASE_EXPIRED_ERROR`);
    the identifying lease id is appended when known. Not retryable —
    the remedy is to call ``browser_navigate`` to start a new session.
    """
    message = LEASE_EXPIRED_ERROR
    if lease_id:
        message = "%s (lease %s)" % (message, lease_id)
    return ToolResult(
        ok=False,
        content=message,
        lease_id=lease_id,
        ttl_remaining_seconds=0.0,
        error=message,
        retryable=False,
    )


def browser_unhealthy_error(lease_id: Optional[str] = None) -> ToolResult:
    """Build the prescribed browser-unhealthy failure envelope.

    The message is the fixed contract string
    (:data:`BROWSER_UNHEALTHY_ERROR`). This one IS retryable: the
    pool detects and heals the dead connection by the next acquire, so
    the agent is told to retry in a moment.
    """
    message = BROWSER_UNHEALTHY_ERROR
    if lease_id:
        message = "%s (lease %s)" % (message, lease_id)
    return ToolResult(
        ok=False,
        content=message,
        lease_id=lease_id,
        ttl_remaining_seconds=None,
        error=message,
        retryable=True,
    )


def pool_exhausted_error(active_leases: int) -> ToolResult:
    """Build the prescribed pool-exhaustion failure envelope.

    The message reports how many leases are currently active. This one
    IS retryable: a lease may free up shortly, so the agent is told to
    retry in a moment.
    """
    message = "pool exhausted, %d leases active, retry shortly" % active_leases
    return ToolResult(
        ok=False,
        content=message,
        lease_id=None,
        ttl_remaining_seconds=None,
        error=message,
        retryable=True,
    )
