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

#: The reminder every navigate response ends with, so the agent never
#: forgets that leases are bounded and explicitly releasable.
RELEASE_REMINDER = "Session lease active. Call browser_release when done, or let the TTL lapse."

__all__ = [
    "RELEASE_REMINDER",
    "browser_click",
    "browser_click_at",
    "browser_drag",
    "browser_evaluate",
    "browser_navigate",
    "browser_press_key",
    "browser_release",
    "browser_resize",
    "browser_scroll",
    "browser_screenshot",
    "browser_status",
    "browser_type",
]


def browser_navigate(url: str) -> ToolResult:
    """Navigate to ``url``, acquiring the default session's lease."""
    return default_tools().navigate(url)


def browser_click(selector: str) -> ToolResult:
    """Click ``selector`` on the active page."""
    return default_tools().click(selector)


def browser_click_at(
    x: float,
    y: float,
    timeout_seconds: float | None = None,
) -> ToolResult:
    """Click at viewport ``x``/``y`` CSS pixels on the active page."""
    return default_tools().click_at(x, y, timeout_seconds=timeout_seconds)


def browser_drag(
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    steps: int = 10,
) -> ToolResult:
    """Drag between two viewport coordinate pairs on the active page."""
    return default_tools().drag(x1, y1, x2, y2, steps=steps)


def browser_resize(width: int, height: int) -> ToolResult:
    """Resize the active page's viewport to ``width`` x ``height``."""
    return default_tools().resize(width, height)


def browser_scroll(
    delta_x: float,
    delta_y: float,
    x: float | None = None,
    y: float | None = None,
) -> ToolResult:
    """Scroll the active page by a wheel-event delta."""
    return default_tools().scroll(delta_x, delta_y, x=x, y=y)


def browser_type(selector: str, text: str, clear_first: bool = False) -> ToolResult:
    """Type ``text`` into ``selector``."""
    return default_tools().type_text(selector, text, clear_first=clear_first)


def browser_press_key(key: str, element: str | None = None) -> ToolResult:
    """Send a key press to the active page."""
    return default_tools().press_key(key, element=element)


def browser_evaluate(js: str) -> ToolResult:
    """Evaluate ``js`` in the active page."""
    return default_tools().evaluate(js)


def browser_screenshot(
    full_page: bool = False,
    selector: str | None = None,
) -> ToolResult:
    """Capture the active page as a PNG artifact."""
    return default_tools().screenshot(full_page=full_page, selector=selector)


def browser_release() -> ToolResult:
    """Release the default session's lease (idempotent)."""
    return default_tools().release()


def browser_status() -> ToolResult:
    """Report the default session's lease state."""
    return default_tools().status()
