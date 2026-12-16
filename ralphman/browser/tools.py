"""Signatures and contracts for the eight browser tools.

The browser tool surface exposes exactly eight tools to the agent:

=================  ====================================================
``browser_navigate``  Start (or restart) a session; acquires a lease.
``browser_click``     Click an element on the active page.
``browser_type``      Type text into an element on the active page.
``browser_press_key`` Send a key press to the active page.
``browser_evaluate``  Run a JavaScript snippet on the active page.
``browser_screenshot``Capture the page as an image.
``browser_release``   Explicitly release the lease; no-op if none.
``browser_status``    Report the current lease and its remaining TTL.
=================  ====================================================

Contract rules every tool follows (enforced by the envelope layer)
------------------------------------------------------------------
* Every tool returns a :class:`~ralphman.browser.types.ToolResult` —
  never a raw string, never a raised exception crossing the tool
  boundary. Failures come back as ``ok=False`` envelopes with a
  human-readable ``error`` and a ``retryable`` flag.
* Every successful result carries the ``lease_id`` it acted under and
  ``ttl_remaining_seconds`` — the remaining lease life at response
  time — so the agent always knows which session it is in and how long
  it has left.
* State mutations (navigate, click, type, press_key, evaluate)
  conclude their text content with a state summary of the page: the
  current URL and a concise accessibility-tree extract. Read-only
  tools (screenshot, status) report state without mutating it.
* Lease semantics: a lease is acquired by ``browser_navigate`` and
  lives for a TTL window; every other tool requires a live lease and
  answers with the prescribed expired-lease error (remedy: call
  ``browser_navigate`` again) when the lease has lapsed.
  ``browser_release`` is idempotent — releasing with no lease is a
  no-op success.

This module currently declares the contracts as signatures; the
implementations land with the session-manager and pool work.
"""

from __future__ import annotations

from typing import Optional

from ralphman.browser.types import ToolResult

__all__ = [
    "browser_navigate",
    "browser_click",
    "browser_type",
    "browser_press_key",
    "browser_evaluate",
    "browser_screenshot",
    "browser_release",
    "browser_status",
]


def browser_navigate(url: str, *, session_id: Optional[str] = None) -> ToolResult:
    """Navigate the session's page to ``url``, starting a session if needed.

    Inputs:
        url: absolute URL to load.
        session_id: the chat/session identity the lease is bound to.

    Contract: acquires (or restarts) a browser lease and returns a
    success envelope whose ``content`` is a state summary of the loaded
    page (final URL plus a concise accessibility-tree extract). The
    envelope carries the new ``lease_id`` and the full
    ``ttl_remaining_seconds``. Calling navigate while a lease is live
    reuses it; after expiry it starts a fresh session.
    """
    raise NotImplementedError("browser tool implementations land in later work")


def browser_click(
    element: str,
    *,
    lease_id: Optional[str] = None,
    timeout_seconds: Optional[float] = None,
) -> ToolResult:
    """Click the element identified by ``element`` on the active page.

    Inputs:
        element: selector or accessibility reference identifying the
            target element.
        lease_id: the lease to act under (defaults to the session's
            current lease).
        timeout_seconds: optional wait for the element to become
            actionable.

    Contract: requires a live lease; an expired lease yields the
    prescribed expired-lease error envelope. On success the ``content``
    is a post-action state summary (URL plus accessibility extract)
    with the lease's ``ttl_remaining_seconds``.
    """
    raise NotImplementedError("browser tool implementations land in later work")


def browser_type(
    element: str,
    text: str,
    *,
    lease_id: Optional[str] = None,
    clear_first: bool = False,
) -> ToolResult:
    """Type ``text`` into the element identified by ``element``.

    Inputs:
        element: selector or accessibility reference for the target.
        text: the text to enter.
        lease_id: the lease to act under.
        clear_first: when True, clear the field before typing.

    Contract: requires a live lease (expired lease -> prescribed
    expired-lease error). On success the ``content`` is a state
    summary confirming the typed value, with
    ``ttl_remaining_seconds`` for the lease.
    """
    raise NotImplementedError("browser tool implementations land in later work")


def browser_press_key(
    key: str,
    *,
    lease_id: Optional[str] = None,
    element: Optional[str] = None,
) -> ToolResult:
    """Send a key press (e.g. ``Enter``, ``Tab``, ``Escape``) to the page.

    Inputs:
        key: key name to press.
        lease_id: the lease to act under.
        element: optional selector to focus before pressing.

    Contract: requires a live lease (expired lease -> prescribed
    expired-lease error). On success the ``content`` is a post-action
    state summary with ``ttl_remaining_seconds``.
    """
    raise NotImplementedError("browser tool implementations land in later work")


def browser_evaluate(
    expression: str,
    *,
    lease_id: Optional[str] = None,
) -> ToolResult:
    """Evaluate a JavaScript ``expression`` on the active page.

    Inputs:
        expression: JavaScript source evaluated in page context.
        lease_id: the lease to act under.

    Contract: requires a live lease (expired lease -> prescribed
    expired-lease error). The ``content`` reports the JSON-serialised
    evaluation result followed by a brief state summary; the raw
    value is also available in ``data``. ``ttl_remaining_seconds`` is
    included as usual.
    """
    raise NotImplementedError("browser tool implementations land in later work")


def browser_screenshot(
    *,
    lease_id: Optional[str] = None,
    full_page: bool = False,
) -> ToolResult:
    """Capture the active page as an image.

    Inputs:
        lease_id: the lease to act under.
        full_page: when True, capture the whole scrollable page.

    Contract: requires a live lease (expired lease -> prescribed
    expired-lease error). Read-only: the page state is unchanged.
    The envelope's ``content`` captions the capture and ``data``
    carries the image payload reference; ``ttl_remaining_seconds`` is
    included as usual.
    """
    raise NotImplementedError("browser tool implementations land in later work")


def browser_release(*, lease_id: Optional[str] = None) -> ToolResult:
    """Release the browser lease, tearing down the session's context.

    Inputs:
        lease_id: the lease to release (defaults to the session's
            current lease).

    Contract: idempotent no-op success — releasing with no live lease
    returns an ``ok`` envelope saying there was nothing to release,
    with ``ttl_remaining_seconds`` of 0. When a lease was live it is
    torn down and the envelope confirms the release.
    """
    raise NotImplementedError("browser tool implementations land in later work")


def browser_status(*, lease_id: Optional[str] = None) -> ToolResult:
    """Report the current lease state without mutating the page.

    Inputs:
        lease_id: the lease to report on (defaults to the session's
            current lease).

    Contract: read-only. ``content`` describes whether a lease is
    live, its id, and ``ttl_remaining_seconds`` — the remaining life
    at the moment of the call. With no lease, returns an ``ok``
    envelope stating there is no active session.
    """
    raise NotImplementedError("browser tool implementations land in later work")
