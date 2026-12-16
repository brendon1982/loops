"""Tool implementations for the eight browser tools.

The contracts live in :mod:`ralphman.browser.types`; this module turns
them into behavior on top of the session layer
(:mod:`ralphman.browser.session`).

How it fits together
--------------------
:class:`BrowserTools` is the injection seam: the session manager, the
artifact base directory, the page factory, and the clock all come in
through the constructor. The eight module-level functions below are
thin wrappers over a lazily built default instance (``default_tools()``).

The lease semantics (navigate as implicit acquire, expired-lease
remedies, idempotent release, status without a lease) are the contract
from :mod:`ralphman.browser.types`; each method below implements them.
"""

from __future__ import annotations

import logging
import os
from typing import Any, Callable, Optional

logger = logging.getLogger(__name__)

from ralphman.browser.artifacts import (
    artifact_size,
    capture_screenshot,
    default_artifact_base,
)
from ralphman.browser.pool import PoolExhausted
from ralphman.browser.session import (
    LeaseExpiredError,
    LeaseOwnershipError,
    SessionManager,
)
from ralphman.browser.summary import page_state_summary
from ralphman.browser.types import (
    BrowserLease,
    ToolResult,
    lease_expired_error,
    pool_exhausted_error,
)

__all__ = [
    "BrowserTools",
    "RELEASE_REMINDER",
    "browser_navigate",
    "browser_click",
    "browser_type",
    "browser_press_key",
    "browser_evaluate",
    "browser_screenshot",
    "browser_release",
    "browser_status",
    "default_tools",
]

#: The reminder every navigate response ends with, so the agent never
#: forgets that leases are bounded and explicitly releasable.
RELEASE_REMINDER = "Session lease active. Call browser_release when done, or let the TTL lapse."


def _default_page_factory(context: Any) -> Any:
    """Open a new page on the lease's context."""
    return context.new_page()


def _default_clock() -> Any:
    """Real wall clock; tests inject the shared ``FakeClock`` seam."""
    from shared.clock import RealClock

    return RealClock()


class BrowserTools:
    """The eight browser tools, wired to an injectable session layer.

    Parameters
    ----------
    session:
        The :class:`~ralphman.browser.session.SessionManager` that
        hands out chat-owned leases. Required -- the tools have no
        meaning without the session layer.
    chat_id:
        The chat identity every call in this instance acts for. The
        session manager keys leases by chat, so ownership is
        structural.
    artifact_base:
        Root directory for per-lease artifact directories (screenshots
        and future exports). Defaults to the sandboxed data-dir
        location from :mod:`ralphman.browser.artifacts`.
    page_factory:
        ``factory(context) -> page``; injectable seam used when a lease
        has no page yet (navigate creates one).
    clock:
        Shared clock (``shared/clock.py`` protocol) for TTL math in
        envelopes; defaults to the real clock.
    """

    def __init__(
        self,
        session: SessionManager,
        chat_id: str,
        *,
        artifact_base: Optional[str] = None,
        page_factory: Optional[Callable[[Any], Any]] = None,
        clock: Optional[Any] = None,
    ) -> None:
        if not chat_id or not isinstance(chat_id, str):
            raise ValueError("chat_id must be a non-empty string")
        self._session = session
        self._chat_id = chat_id
        self._artifact_base = artifact_base
        self._page_factory = page_factory or _default_page_factory
        self._clock = clock or _default_clock()

    # -- lease resolution ---------------------------------------------------

    def _resolve_live(self) -> Any:
        """Resolve the chat's live lease, or the prescribed failure envelope."""
        try:
            lease = self._session.get(self._chat_id)
        except LeaseExpiredError as exc:
            return _expired_result(exc)
        if lease is None:
            return _expired_result(None)
        return lease

    # -- the eight tools -----------------------------------------------------

    def navigate(self, url: str) -> ToolResult:
        """Acquire (or reuse) the chat's lease and load ``url`` in it."""
        try:
            lease = self._session.acquire(self._chat_id)
        except PoolExhausted as exc:
            return pool_exhausted_error(exc.active_leases)
        except LeaseOwnershipError as exc:
            # acquire keys by chat, so this only fires if the session
            # layer surfaces ownership trouble; report it as a failure
            # envelope rather than raising across the tool boundary.
            logger.warning(
                "lease ownership conflict for chat %s", self._chat_id,
                exc_info=True,
            )
            return ToolResult(
                ok=False,
                content=str(exc),
                error=str(exc),
                retryable=False,
            )
        try:
            page = self._ensure_page(lease)
            page.goto(url)
            title = page.title()
        except Exception as exc:
            logger.warning(
                "navigation to %s failed for chat %s", url, self._chat_id,
                exc_info=True,
            )
            return ToolResult(
                ok=False,
                content="navigation failed: %s" % exc,
                lease_id=lease.lease_id,
                ttl_remaining_seconds=self._session.ttl_remaining(self._chat_id),
                error="navigation failed: %s" % exc,
            )
        final_url = page.url
        summary = page_state_summary(page)
        ttl = self._session.ttl_remaining(self._chat_id)
        lines = []
        if title:
            lines.append("loaded '%s'" % title)
        else:
            lines.append("navigated")
        lines.append("url: %s" % final_url)
        lines.append(summary)
        lines.append(
            "lease: %s (ttl %.0fs) — %s" % (lease.lease_id, ttl or 0.0, RELEASE_REMINDER)
        )
        return ToolResult(
            ok=True,
            content="\n".join(lines),
            lease_id=lease.lease_id,
            ttl_remaining_seconds=ttl,
            data={"final_url": final_url, "title": title},
        )

    def click(self, selector: str, timeout_seconds: Optional[float] = None) -> ToolResult:
        """Click ``selector`` and report the resulting state."""
        lease = self._resolve_live()
        if isinstance(lease, ToolResult):
            return lease
        return self._act(lease, lambda page: page.locator(selector).first.click(
            timeout=_timeout_ms(timeout_seconds)
        ))

    def type_text(
        self,
        selector: str,
        text: str,
        *,
        clear_first: bool = False,
    ) -> ToolResult:
        """Type ``text`` into ``selector`` and report the resulting state."""
        lease = self._resolve_live()
        if isinstance(lease, ToolResult):
            return lease

        def _type(page: Any) -> None:
            locator = page.locator(selector).first
            if clear_first:
                locator.fill("")
            locator.type(text)

        return self._act(lease, _type)

    def press_key(self, key: str, element: Optional[str] = None) -> ToolResult:
        """Press ``key`` (optionally after focusing ``element``)."""
        lease = self._resolve_live()
        if isinstance(lease, ToolResult):
            return lease

        def _press(page: Any) -> None:
            if element is not None:
                page.locator(element).first.focus()
            page.keyboard.press(key)

        return self._act(lease, _press)

    def evaluate(self, expression: str) -> ToolResult:
        """Evaluate ``expression`` in the page and serialize the result."""
        lease = self._resolve_live()
        if isinstance(lease, ToolResult):
            return lease

        def _run(page: Any) -> str:
            value = page.evaluate(expression)
            serialized = _serialize_result(value)
            return serialized if serialized is not None else "undefined"

        def _body(page: Any) -> str:
            line = _run(page)
            return "result: %s\n%s" % (line, page_state_summary(page))

        return self._act(lease, _body, summarize=False)

    def screenshot(
        self,
        *,
        full_page: bool = False,
        selector: Optional[str] = None,
    ) -> ToolResult:
        """Capture the page (or ``selector``) as a PNG artifact."""
        lease = self._resolve_live()
        if isinstance(lease, ToolResult):
            return lease
        base = self._artifact_base or default_artifact_base()

        def _shoot(page: Any) -> str:
            return capture_screenshot(
                page, base, lease.lease_id,
                full_page=full_page, selector=selector,
            )

        result = self._act(lease, _shoot, summarize=False)
        path = result.data if result.ok else None
        if not result.ok:
            result.content = "screenshot failed: %s" % result.error
            return result
        caption = "screenshot saved to %s" % path
        if selector is not None:
            caption = "screenshot of %s saved to %s" % (selector, path)
        return ToolResult(
            ok=True,
            content=caption,
            lease_id=result.lease_id,
            ttl_remaining_seconds=result.ttl_remaining_seconds,
            data={"path": path, "bytes": artifact_size(path)},
        )

    def release(self) -> ToolResult:
        """Release the chat's lease; no-op success when none is held."""
        released = self._session.release(self._chat_id)
        if not released:
            return ToolResult(
                ok=True,
                content="no active lease; nothing to release",
                lease_id=None,
                ttl_remaining_seconds=0.0,
            )
        return ToolResult(
            ok=True,
            content="lease released; browser context closed",
            lease_id=None,
            ttl_remaining_seconds=0.0,
        )

    def status(self) -> ToolResult:
        """Report lease state; never requires a live lease."""
        try:
            lease = self._session.get(self._chat_id)
        except LeaseExpiredError as exc:
            return ToolResult(
                ok=True,
                content=(
                    "lease lapsed; call browser_navigate to start a new "
                    "session"
                ),
                lease_id=exc.lease_id,
                ttl_remaining_seconds=0.0,
            )
        if lease is None:
            return ToolResult(
                ok=True,
                content="no lease held",
                lease_id=None,
                ttl_remaining_seconds=None,
            )
        ttl = self._session.ttl_remaining(self._chat_id)
        lines = ["lease held: %s (ttl %.0fs)" % (lease.lease_id, ttl or 0.0)]
        page = getattr(lease, "page", None)
        if page is not None:
            try:
                lines.append("url: %s" % page.url)
                lines.append("title: %s" % page.title())
            except Exception:
                logger.debug("status page probe failed", exc_info=True)
                lines.append("page: unavailable")
        else:
            lines.append("page: none opened")
        return ToolResult(
            ok=True,
            content="\n".join(lines),
            lease_id=lease.lease_id,
            ttl_remaining_seconds=ttl,
        )

    # -- internals -----------------------------------------------------------

    def _ensure_page(self, lease: BrowserLease) -> Any:
        """Return the lease's page, opening one through the factory."""
        page = getattr(lease, "page", None)
        if page is not None:
            return page
        context = lease.context
        if context is None:
            # A lease whose context died is, for tool purposes, gone.
            raise LeaseExpiredError(
                lease.lease_id, lease_expired_error(lease.lease_id)
            )
        page = self._page_factory(context)
        lease.page = page
        return page

    def _act(
        self,
        lease: BrowserLease,
        action: Callable[[Any], Any],
        *,
        summarize: bool = True,
    ) -> ToolResult:
        """Run ``action`` on the lease's page under a refreshed TTL.

        The shared action skeleton: slide the TTL, resolve the page, run
        the action, optionally append the state summary, and wrap
        everything in the envelope. Failures become ``ok=False``
        envelopes (expired leases keep their prescribed remedy text);
        nothing raises across the tool boundary.
        """
        try:
            self._session.touch(self._chat_id)
            page = self._ensure_page(lease)
            value = action(page)
        except LeaseExpiredError as exc:
            return _expired_result(exc)
        except LeaseOwnershipError as exc:
            return ToolResult(
                ok=False,
                content=str(exc),
                error=str(exc),
                retryable=False,
            )
        except Exception as exc:
            logger.warning(
                "browser action failed for lease %s", lease.lease_id,
                exc_info=True,
            )
            return ToolResult(
                ok=False,
                content="browser action failed: %s" % exc,
                lease_id=lease.lease_id,
                ttl_remaining_seconds=self._session.ttl_remaining(self._chat_id),
                error="browser action failed: %s" % exc,
            )
        lines = []
        if summarize:
            lines.append(page_state_summary(page))
        elif isinstance(value, str) and value:
            lines.append(value)
        ttl = self._session.ttl_remaining(self._chat_id)
        return ToolResult(
            ok=True,
            content="\n".join(lines) if lines else "done",
            lease_id=lease.lease_id,
            ttl_remaining_seconds=ttl,
            data=value,
        )


def _serialize_result(value: Any) -> Optional[str]:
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


def _expired_result(exc: Optional[LeaseExpiredError]) -> ToolResult:
    """Build the prescribed envelope from an expiry (or bare None)."""
    if exc is not None:
        return exc.result
    return lease_expired_error(None)


def _timeout_ms(timeout_seconds: Optional[float]) -> Optional[float]:
    if timeout_seconds is None:
        return None
    return max(timeout_seconds, 0.0) * 1000.0



# -- default instance and module-level wrappers --------------------------------

_default_instance: Optional[BrowserTools] = None


def default_tools(chat_id: str = "browser") -> BrowserTools:
    """The :class:`BrowserTools` behind the module-level names, built
    lazily with a production session manager. The default ``chat_id``
    (``"browser"``) is the single-user chat the wrappers act for;
    per-chat callers build their own instances instead."""
    global _default_instance
    if _default_instance is None:
        _default_instance = BrowserTools(SessionManager(), chat_id)
    return _default_instance


def browser_navigate(url: str) -> ToolResult:
    """Navigate to ``url``, acquiring the chat's lease if needed."""
    return default_tools().navigate(url)


def browser_click(selector: str) -> ToolResult:
    """Click ``selector`` on the active page."""
    return default_tools().click(selector)


def browser_type(selector: str, text: str, clear_first: bool = False) -> ToolResult:
    """Type ``text`` into ``selector``."""
    return default_tools().type_text(selector, text, clear_first=clear_first)


def browser_press_key(key: str, element: Optional[str] = None) -> ToolResult:
    """Send a key press to the active page."""
    return default_tools().press_key(key, element=element)


def browser_evaluate(js: str) -> ToolResult:
    """Evaluate ``js`` in the active page."""
    return default_tools().evaluate(js)


def browser_screenshot(
    full_page: bool = False,
    selector: Optional[str] = None,
) -> ToolResult:
    """Capture the active page as a PNG artifact."""
    return default_tools().screenshot(full_page=full_page, selector=selector)


def browser_release() -> ToolResult:
    """Release the chat's lease (idempotent)."""
    return default_tools().release()


def browser_status() -> ToolResult:
    """Report the chat's lease state."""
    return default_tools().status()
