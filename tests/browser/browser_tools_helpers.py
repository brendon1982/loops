"""Fake session layer for the browser tools unit tests.

Extracted from ``test_browser_tools.py`` (mechanical split to keep the
modules within the file-size limit). The test module drives
:class:`ralphman.browser.tools.BrowserTools` through this fake layer:

* ``FakePool`` / ``FakeProcess`` / ``FakeContext`` — the pool API the
  session manager uses, with a fake process that opens fake pages;
* ``FakePage`` — a fake page that answers the state-summary probe with a
  canned payload and records every action (``click``, ``mouse_click``,
  ``mouse_move``/``mouse_down``/``mouse_up``, ``goto``, ``screenshot``,
  ``set_viewport_size``, ...); ``click_raises`` simulates a selector or
  coordinate that never
  succeeds;
* ``make_tools`` / ``_counter_id_factory`` — build a ``BrowserTools``
  instance wired entirely to fakes and a deterministic clock.

No Playwright, browser, real network, or ``ralphman/data`` access
happens here; the real-browser path is covered by
``tests/browser/test_browser_tools_integration.py``.
"""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from ralphman.browser.pool import PoolExhausted  # noqa: E402
from ralphman.browser.session import SessionManager  # noqa: E402
from ralphman.browser.tools import BrowserTools  # noqa: E402
from ralphman.shared.testing import FakeClock  # noqa: E402


class FakePage:
    """Stand-in for a Playwright page.

    Records every interaction the tools perform and answers the summary
    probe with a canned payload. ``click_raises`` simulates a selector
    that never resolves.
    """

    def __init__(self, url: str = "about:blank") -> None:
        self.url = url
        self.viewport_size: dict | None = None
        self.title_text = "fake page"
        self.actions: list = []
        self.click_raises: Exception | None = None
        self.keyboard = _FakeKeyboard(self)
        self.mouse = _FakeMouse(self)

    # navigation --------------------------------------------------------

    def goto(self, url: str) -> None:
        self.actions.append(("goto", url))
        self.url = url

    def title(self) -> str:
        return self.title_text

    # interactions --------------------------------------------------------

    def locator(self, selector: str) -> "_FakeLocator":
        return _FakeLocator(self, selector)

    def evaluate(self, expression: str):
        # The state-summary probe arrives as the shared JS thunk; the
        # tools' own expressions are matched exactly below.
        if isinstance(expression, str) and expression.lstrip().startswith("("):
            self.actions.append(("evaluate", "summary-probe"))
            return {
                "url": self.url,
                "title": self.title_text,
                "dialogs": ["#modal"],
                "overlay": True,
                "forms": 1,
                "inputs": 2,
                "links": 3,
                "images": 0,
            }
        self.actions.append(("evaluate", expression))
        if expression == "1 + 1":
            return 2
        if expression == "undefined-ish":
            return None
        if expression == "not-json":
            return object()
        return {"echo": expression}

    def screenshot(self, path: str, **kwargs) -> None:
        self.actions.append(("screenshot", path, kwargs))
        _write_png(path)

    def set_viewport_size(self, size: dict) -> None:
        if self.click_raises is not None:
            raise self.click_raises
        self.actions.append(("set_viewport_size", size))
        self.viewport_size = dict(size)


class _FakeKeyboard:
    def __init__(self, page: FakePage) -> None:
        self._page = page

    def press(self, key: str) -> None:
        self._page.actions.append(("press", key))


class _FakeMouse:
    """Stands in for Playwright's ``page.mouse`` coordinate API."""

    def __init__(self, page: FakePage) -> None:
        self._page = page

    def click(self, x: float, y: float, timeout=None) -> None:
        if self._page.click_raises is not None:
            raise self._page.click_raises
        self._page.actions.append(("mouse_click", x, y))

    def move(self, x: float, y: float, *, steps=None) -> None:
        if self._page.click_raises is not None:
            raise self._page.click_raises
        self._page.actions.append(("mouse_move", x, y, steps))

    def down(self) -> None:
        if self._page.click_raises is not None:
            raise self._page.click_raises
        self._page.actions.append(("mouse_down",))

    def up(self) -> None:
        if self._page.click_raises is not None:
            raise self._page.click_raises
        self._page.actions.append(("mouse_up",))

    def wheel(self, delta_x: float, delta_y: float) -> None:
        if self._page.click_raises is not None:
            raise self._page.click_raises
        self._page.actions.append(("wheel", delta_x, delta_y))


class _FakeLocator:
    def __init__(self, page: FakePage, selector: str) -> None:
        self._page = page
        self._selector = selector

    @property
    def first(self) -> "_FakeLocator":
        return self

    def click(self, timeout=None) -> None:
        if self._page.click_raises is not None:
            raise self._page.click_raises
        self._page.actions.append(("click", self._selector))

    def type(self, text: str) -> None:
        self._page.actions.append(("type", self._selector, text))

    def fill(self, value: str) -> None:
        self._page.actions.append(("fill", self._selector, value))

    def focus(self) -> None:
        self._page.actions.append(("focus", self._selector))

    def screenshot(self, path: str, **kwargs) -> None:
        self._page.actions.append(("screenshot-el", path, kwargs))
        _write_png(path)


def _write_png(path: str) -> None:
    """A tiny file standing in for a PNG (the fake writes no real image)."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(b"\x89PNG fake")


class FakeProcess:
    def __init__(self) -> None:
        self.closed = False
        self.contexts: list = []

    def new_context(self) -> "FakeContext":
        context = FakeContext()
        self.contexts.append(context)
        return context

    def close(self) -> None:
        self.closed = True


class FakeContext:
    def __init__(self) -> None:
        self.closed = False
        #: Pages opened on this context (via the injected page factory).
        self.pages: list = []

    def new_page(self) -> FakePage:
        page = FakePage()
        self.pages.append(page)
        return page

    def close(self) -> None:
        self.closed = True


class FakePool:
    """Mirrors the pool API the session manager uses."""

    def __init__(self, size: int = 3, *, exhaust: bool = False) -> None:
        self.max_size = size
        self.processes = [FakeProcess() for _ in range(size)]
        self.leased: list = []
        self.exhaust = exhaust

    def acquire_process(self, timeout: float = 12.0):
        if self.exhaust and len(self.leased) >= self.max_size:
            raise PoolExhausted(len(self.leased))
        for proc in self.processes:
            if proc not in self.leased:
                self.leased.append(proc)
                return proc
        raise PoolExhausted(len(self.leased))

    def release_process(self, proc) -> None:
        if proc in self.leased:
            self.leased.remove(proc)

    @property
    def active_leases(self) -> int:
        return len(self.leased)


def make_tools(clock=None, *, chat_id: str = "chat-a", pool_size: int = 3,
               exhaust: bool = False, artifact_base: str | None = None):
    """Build a BrowserTools instance wired entirely to fakes."""
    clock = clock if clock is not None else FakeClock(start=1000.0)
    pool = FakePool(pool_size, exhaust=exhaust)
    manager = SessionManager(
        pool,
        clock=clock,
        ttl_seconds=100.0,
        lease_id_factory=_counter_id_factory(),
    )
    tools = BrowserTools(
        manager,
        chat_id,
        artifact_base=artifact_base,
        clock=clock,
    )
    return tools, manager, pool, clock


def _counter_id_factory():
    counter = {"n": 0}

    def factory() -> str:
        counter["n"] += 1
        return "lease-%d" % counter["n"]

    return factory


__all__ = [
    "BrowserTools",
    "FakeContext",
    "FakePage",
    "FakePool",
    "FakeProcess",
    "make_tools",
    "unittest",
]
