"""Unit tests for :mod:`ralphman.browser.tools` with a fake session layer.

Every external boundary is a fake: the pool (:class:`FakePool` and
friends below), the browser context/page (a fake page that answers the
summary probe and records actions), the artifact directory (a temp dir
passed through the ``artifact_base`` seam), and time (the shared
``FakeClock``). No Playwright, no browser, no real network, and no
``ralphman/data`` writes here; the real-browser path is covered by
``tests/test_browser_tools_integration.py``.
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ralphman.browser.artifacts import default_artifact_base  # noqa: E402
from ralphman.browser.pool import PoolExhausted  # noqa: E402
from ralphman.browser.session import SessionManager  # noqa: E402
from ralphman.browser.tools import RELEASE_REMINDER, BrowserTools  # noqa: E402
from ralphman.browser.types import LEASE_EXPIRED_ERROR  # noqa: E402
from shared.testing import FakeClock  # noqa: E402


class FakePage:
    """Stand-in for a Playwright page.

    Records every interaction the tools perform and answers the summary
    probe with a canned payload. ``click_raises`` simulates a selector
    that never resolves.
    """

    def __init__(self, url: str = "about:blank") -> None:
        self.url = url
        self.title_text = "fake page"
        self.actions: list = []
        self.click_raises: Exception | None = None
        self.keyboard = _FakeKeyboard(self)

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


class _FakeKeyboard:
    def __init__(self, page: FakePage) -> None:
        self._page = page

    def press(self, key: str) -> None:
        self._page.actions.append(("press", key))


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


class NavigateTests(unittest.TestCase):
    def test_navigate_acquires_lease_and_reports_state(self):
        tools, manager, pool, clock = make_tools()
        result = tools.navigate("https://example.com/page")
        self.assertTrue(result.ok)
        self.assertEqual(result.lease_id, "lease-1")
        self.assertEqual(result.ttl_remaining_seconds, 100.0)
        self.assertEqual(pool.active_leases, 1)
        # The response carries title, final URL, lease id, TTL, and the
        # release reminder.
        self.assertIn("fake page", result.content)
        self.assertIn("https://example.com/page", result.content)
        self.assertIn("lease-1", result.content)
        self.assertIn(RELEASE_REMINDER, result.content)
        self.assertEqual(result.data["final_url"], "https://example.com/page")
        self.assertEqual(result.data["title"], "fake page")

    def test_navigate_within_live_lease_reuses_session(self):
        tools, manager, pool, clock = make_tools()
        first = tools.navigate("https://example.com/one")
        clock.advance(30.0)
        second = tools.navigate("https://example.com/two")
        self.assertEqual(first.lease_id, second.lease_id)
        self.assertEqual(pool.active_leases, 1)
        # The TTL slid back to the full window on the second navigate.
        self.assertEqual(second.ttl_remaining_seconds, 100.0)
        # A page was opened once and reused for both navigations.
        page = manager.acquire("chat-a").page
        gotos = [a for a in page.actions if a[0] == "goto"]
        self.assertEqual(len(gotos), 2)

    def test_navigate_pool_exhaustion_is_retryable_envelope(self):
        tools, manager, pool, clock = make_tools(pool_size=1, exhaust=True)
        tools.navigate("https://example.com")  # takes the only slot
        tools.navigate("https://example.com/other")
        # The chat already holds a live lease, so navigate reuses it.
        # To force exhaustion, a second chat's tools instance navigates.
        other = BrowserTools(manager, "chat-b", clock=clock)
        exhausted = other.navigate("https://example.com/other")
        self.assertFalse(exhausted.ok)
        self.assertTrue(exhausted.retryable)
        self.assertIn("pool exhausted", exhausted.error)
        self.assertIn("1 leases active", exhausted.error)


class ActionLeaseTests(unittest.TestCase):
    """Every action tool requires a live owned lease."""

    def test_action_without_lease_raises_prescribed_error(self):
        tools, manager, pool, clock = make_tools()
        for call in (
            lambda: tools.click("#btn"),
            lambda: tools.type_text("#input", "hi"),
            lambda: tools.press_key("Enter"),
            lambda: tools.evaluate("1 + 1"),
            lambda: tools.screenshot(),
        ):
            result = call()
            self.assertFalse(result.ok)
            self.assertEqual(result.error, LEASE_EXPIRED_ERROR)
            self.assertFalse(result.retryable)
            self.assertEqual(result.ttl_remaining_seconds, 0.0)

    def test_action_with_expired_lease_raises_prescribed_error(self):
        tools, manager, pool, clock = make_tools()
        tools.navigate("https://example.com")
        clock.advance(100.0)  # the lease lapses
        result = tools.click("#btn")
        self.assertFalse(result.ok)
        # The prescribed remedy text, plus the identifying lease id the
        # session layer knows the error carries.
        self.assertIn(LEASE_EXPIRED_ERROR, result.error)
        self.assertIn("lease-1", result.error)
        self.assertFalse(result.retryable)

    def test_click_records_action_and_returns_state_summary(self):
        tools, manager, pool, clock = make_tools()
        tools.navigate("https://example.com")
        result = tools.click("#go")
        self.assertTrue(result.ok)
        self.assertEqual(result.lease_id, "lease-1")
        self.assertGreater(result.ttl_remaining_seconds, 0)
        page = manager.get("chat-a").page
        self.assertIn(("click", "#go"), page.actions)
        # The state summary is in the reply.
        self.assertIn("open dialogs: #modal", result.content)
        self.assertIn("modal overlay: visible", result.content)

    def test_click_failure_is_envelope_not_raise(self):
        tools, manager, pool, clock = make_tools()
        tools.navigate("https://example.com")
        page = manager.get("chat-a").page
        page.click_raises = RuntimeError("no element matches #ghost")
        result = tools.click("#ghost")
        self.assertFalse(result.ok)
        self.assertIn("no element matches", result.error)

    def test_type_records_typed_text(self):
        tools, manager, pool, clock = make_tools()
        tools.navigate("https://example.com")
        result = tools.type_text("#search", "ralphman")
        self.assertTrue(result.ok)
        page = manager.get("chat-a").page
        self.assertIn(("type", "#search", "ralphman"), page.actions)

    def test_press_key_records_key_and_optional_focus(self):
        tools, manager, pool, clock = make_tools()
        tools.navigate("https://example.com")
        self.assertTrue(tools.press_key("Enter").ok)
        self.assertTrue(tools.press_key("Escape", element="#modal").ok)
        page = manager.get("chat-a").page
        self.assertIn(("press", "Enter"), page.actions)
        self.assertIn(("focus", "#modal"), page.actions)
        self.assertIn(("press", "Escape"), page.actions)

    def test_evaluate_serializes_result(self):
        tools, manager, pool, clock = make_tools()
        tools.navigate("https://example.com")
        result = tools.evaluate("1 + 1")
        self.assertTrue(result.ok)
        self.assertIn("result: 2", result.content)
        undefined = tools.evaluate("undefined-ish")
        self.assertIn("undefined", undefined.content)
        not_json = tools.evaluate("not-json")
        self.assertIn("result:", not_json.content)

    def test_activity_slides_ttl(self):
        tools, manager, pool, clock = make_tools()
        tools.navigate("https://example.com")
        clock.advance(60.0)
        result = tools.click("#go")
        self.assertTrue(result.ok)
        self.assertEqual(result.ttl_remaining_seconds, 100.0)


class ScreenshotTests(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory(prefix="tools-artifacts-")
        self.addCleanup(self._tmpdir.cleanup)
        self.base = os.path.join(self._tmpdir.name, "artifacts")

    def test_default_base_is_under_the_os_temp_dir(self):
        # No artifact_base injected: the default base is the shared
        # resolver's OS-temp location, never a data dir.
        base = default_artifact_base()
        self.assertEqual(
            base,
            os.path.join(tempfile.gettempdir(), "browser-artifacts"),
        )
        # The no-injection construction path captures under that
        # default base, resolved at call time.
        tools, manager, pool, clock = make_tools()
        tools.navigate("https://example.com")
        saved = tempfile.tempdir
        temp_root = None
        try:
            with tempfile.TemporaryDirectory() as sandbox:
                temp_root = os.path.realpath(sandbox)
                tempfile.tempdir = sandbox
                result = tools.screenshot()
                # The fake page wrote the PNG inside the sandbox; the
                # dir cleanup below must not be the reason it exists.
                self.assertTrue(os.path.isfile(result.data["path"]))
        finally:
            tempfile.tempdir = saved
        self.assertTrue(result.ok)
        # Per-lease dir under the OS-temp artifact base, inside the
        # sandbox the capture ran under (nothing touched the real
        # temp tree or any data dir). realpath absorbs the 8.3
        # short-path form Windows may hand back.
        self.assertEqual(
            os.path.realpath(os.path.dirname(result.data["path"])),
            os.path.join(temp_root, "browser-artifacts", "lease-1"),
        )

    def test_screenshot_writes_png_under_per_lease_dir(self):
        tools, manager, pool, clock = make_tools(artifact_base=self.base)
        tools.navigate("https://example.com")
        result = tools.screenshot()
        self.assertTrue(result.ok)
        path = result.data["path"]
        self.assertTrue(os.path.isfile(path))
        self.assertGreater(result.data["bytes"], 0)
        # Per-lease directory under the injected base.
        self.assertEqual(
            os.path.dirname(path),
            os.path.join(self.base, "lease-1"),
        )
        self.assertIn(path, result.content)

    def test_screenshot_full_page_flag_reaches_capture(self):
        tools, manager, pool, clock = make_tools(artifact_base=self.base)
        tools.navigate("https://example.com")
        result = tools.screenshot(full_page=True)
        self.assertTrue(result.ok)
        page = manager.get("chat-a").page
        shots = [a for a in page.actions if a[0] == "screenshot"]
        self.assertEqual(shots[0][2], {"full_page": True})
        self.assertTrue(os.path.isfile(shots[0][1]))

    def test_screenshot_selector_captures_element(self):
        tools, manager, pool, clock = make_tools(artifact_base=self.base)
        tools.navigate("https://example.com")
        result = tools.screenshot(selector="#hero")
        self.assertTrue(result.ok)
        page = manager.get("chat-a").page
        self.assertTrue(any(a[0] == "screenshot-el" for a in page.actions))
        self.assertIn("#hero", result.content)


class ReleaseTests(unittest.TestCase):
    def test_release_closes_context_and_returns_process(self):
        tools, manager, pool, clock = make_tools()
        tools.navigate("https://example.com")
        lease = manager.get("chat-a")
        context = lease.context
        result = tools.release()
        self.assertTrue(result.ok)
        self.assertTrue(context.closed)
        self.assertEqual(pool.active_leases, 0)

    def test_release_without_lease_is_idempotent_noop(self):
        tools, manager, pool, clock = make_tools()
        first = tools.release()
        self.assertTrue(first.ok)
        self.assertEqual(first.ttl_remaining_seconds, 0.0)
        second = tools.release()
        self.assertTrue(second.ok)
        self.assertIn("nothing to release", second.content)

    def test_release_after_expiry_is_idempotent(self):
        tools, manager, pool, clock = make_tools()
        tools.navigate("https://example.com")
        clock.advance(100.0)
        # The lapsed lease is still held; release cleans it up, and the
        # release after that is a no-op success.
        self.assertTrue(tools.release().ok)
        self.assertTrue(tools.release().ok)


class StatusTests(unittest.TestCase):
    def test_status_without_lease_reports_none(self):
        tools, manager, pool, clock = make_tools()
        result = tools.status()
        self.assertTrue(result.ok)
        self.assertIn("no lease held", result.content)
        self.assertIsNone(result.lease_id)

    def test_status_with_lease_reports_url_title_and_ttl(self):
        tools, manager, pool, clock = make_tools()
        tools.navigate("https://example.com/deep")
        result = tools.status()
        self.assertTrue(result.ok)
        self.assertIn("lease-1", result.content)
        self.assertIn("https://example.com/deep", result.content)
        self.assertIn("fake page", result.content)
        self.assertEqual(result.ttl_remaining_seconds, 100.0)

    def test_status_after_expiry_reports_lapse_without_error(self):
        tools, manager, pool, clock = make_tools()
        tools.navigate("https://example.com")
        clock.advance(100.0)
        result = tools.status()
        self.assertTrue(result.ok)
        self.assertIn("lapsed", result.content)
        self.assertEqual(result.ttl_remaining_seconds, 0.0)


if __name__ == "__main__":
    unittest.main()
