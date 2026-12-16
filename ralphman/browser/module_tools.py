"""Module-level convenience wrappers over the default browser tools.

Thin functions over :func:`ralphman.browser.runtime.default_tools` for
callers that just want the default session (the identity-contract hosts
use :class:`~ralphman.browser.tools.BrowserTools` instances directly
with their own session id).
"""

from __future__ import annotations

from typing import Optional

from ralphman.browser.runtime import default_tools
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


def browser_navigate(url: str) -> ToolResult:
    """Navigate to ``url``, acquiring the default session's lease."""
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
    """Release the default session's lease (idempotent)."""
    return default_tools().release()


def browser_status() -> ToolResult:
    """Report the default session's lease state."""
    return default_tools().status()
