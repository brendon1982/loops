"""Unit tests for :mod:`ralphman.browser.tools` with a fake session layer.

Every external boundary is a fake, provided by
``browser_tools_helpers``: the pool, the browser
context/page, the artifact directory (a temp dir passed through the
``artifact_base`` seam), and time (the shared ``FakeClock``). No
Playwright, no browser, no real network, and no ``ralphman/data``
writes here; the real-browser path is covered by
``tests/browser/test_browser_tools_integration.py``.
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from ralphman.browser.artifacts import default_artifact_base  # noqa: E402
from ralphman.browser.tools import BrowserTools  # noqa: E402
from ralphman.browser.types import LEASE_EXPIRED_ERROR  # noqa: E402
from tests.browser.browser_tools_helpers import make_tools  # noqa: E402


class NavigateTests(unittest.TestCase):
    def test_navigate_acquires_lease_and_reports_state(self):
        tools, manager, pool, clock = make_tools()
        result = tools.navigate("https://example.com")
        self.assertTrue(result.ok)
        self.assertEqual(result.lease_id, "lease-1")
        self.assertGreater(result.ttl_remaining_seconds, 0)
        page = manager.get("chat-a").page
        self.assertIn(("goto", "https://example.com"), page.actions)
        # The reply carries the page-state summary.
        self.assertIn("https://example.com", result.content)
        self.assertIn("fake page", result.content)

    def test_navigate_within_live_lease_reuses_session(self):
        tools, manager, pool, clock = make_tools()
        first = tools.navigate("https://example.com")
        second = tools.navigate("https://example.org")
        self.assertEqual(first.lease_id, second.lease_id)
        self.assertEqual(len(pool.processes), 3)
        self.assertEqual(pool.active_leases, 1)
        page = manager.get("chat-a").page
        gotos = [a for a in page.actions if a[0] == "goto"]
        self.assertEqual(gotos, [("goto", "https://example.com"),
                                 ("goto", "https://example.org")])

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


class ResizeTests(unittest.TestCase):
    def test_resize_sets_viewport_size_and_reports_applied_size(self):
        tools, manager, pool, clock = make_tools()
        tools.navigate("https://example.com")
        result = tools.resize(800, 600)
        self.assertTrue(result.ok)
        self.assertEqual(result.lease_id, "lease-1")
        self.assertGreater(result.ttl_remaining_seconds, 0)
        page = manager.get("chat-a").page
        self.assertIn(("set_viewport_size", {"width": 800,
                                             "height": 600}),
                      page.actions)
        self.assertEqual(page.viewport_size, {"width": 800, "height": 600})
        self.assertIn("800x600", result.content)

    def test_resize_without_lease_returns_prescribed_envelope(self):
        tools, manager, pool, clock = make_tools()
        result = tools.resize(800, 600)
        self.assertFalse(result.ok)
        self.assertEqual(result.error, LEASE_EXPIRED_ERROR)
        self.assertFalse(result.retryable)

    def test_resize_with_expired_lease_returns_prescribed_envelope(self):
        tools, manager, pool, clock = make_tools()
        tools.navigate("https://example.com")
        clock.advance(100.0)  # the lease lapses
        result = tools.resize(800, 600)
        self.assertFalse(result.ok)
        self.assertIn(LEASE_EXPIRED_ERROR, result.error)
        self.assertIn("lease-1", result.error)
        self.assertFalse(result.retryable)

    def test_resize_rejects_invalid_dimensions_with_error_envelope(self):
        tools, manager, pool, clock = make_tools()
        tools.navigate("https://example.com")
        page = manager.get("chat-a").page
        for bad in (0, -5, 3.5, "800", True):
            with self.subTest(dim=bad):
                result = tools.resize(bad, 600)
                self.assertFalse(result.ok)
                self.assertIn("width", result.error)
                self.assertIn("positive integer", result.error)
        result = tools.resize(800, 0)
        self.assertFalse(result.ok)
        self.assertIn("height", result.error)
        # Nothing was applied to the page for the bad input.
        self.assertEqual(
            [a for a in page.actions if a[0] == "set_viewport_size"], [])


class ActionLeaseTests(unittest.TestCase):
    """Every action tool requires a live owned lease."""

    def test_action_without_lease_returns_prescribed_envelope(self):
        tools, manager, pool, clock = make_tools()
        for call in (
            lambda: tools.click("#btn"),
            lambda: tools.click_at(10, 20),
            lambda: tools.resize(800, 600),
            lambda: tools.type_text("#input", "hi"),
            lambda: tools.press_key("Enter"),
            lambda: tools.evaluate("1 + 1"),
            lambda: tools.screenshot(),
        ):
            with self.subTest(call=call):
                result = call()
                self.assertFalse(result.ok)
                self.assertEqual(result.error, LEASE_EXPIRED_ERROR)
                self.assertFalse(result.retryable)
                self.assertEqual(result.ttl_remaining_seconds, 0.0)

    def test_action_with_expired_lease_returns_prescribed_envelope(self):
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

    def test_click_at_records_coordinates_and_returns_state_summary(self):
        tools, manager, pool, clock = make_tools()
        tools.navigate("https://example.com")
        result = tools.click_at(120, 45.5)
        self.assertTrue(result.ok)
        self.assertEqual(result.lease_id, "lease-1")
        self.assertGreater(result.ttl_remaining_seconds, 0)
        page = manager.get("chat-a").page
        self.assertIn(("mouse_click", 120, 45.5), page.actions)
        # The state summary is in the reply, like every other action.
        self.assertIn("open dialogs: #modal", result.content)

    def test_click_at_timeout_reaches_the_mouse_call(self):
        tools, manager, pool, clock = make_tools()
        tools.navigate("https://example.com")
        seen: dict = {}
        page = manager.get("chat-a").page
        original_click = page.mouse.click

        def _spy_click(x, y, timeout=None):
            seen["timeout"] = timeout
            original_click(x, y)

        page.mouse.click = _spy_click
        self.assertTrue(tools.click_at(5, 6, timeout_seconds=2).ok)
        self.assertEqual(seen["timeout"], 2000.0)

    def test_click_at_failure_is_envelope_not_raise(self):
        tools, manager, pool, clock = make_tools()
        tools.navigate("https://example.com")
        page = manager.get("chat-a").page
        page.click_raises = RuntimeError("page crashed")
        result = tools.click_at(1, 2)
        self.assertFalse(result.ok)
        self.assertIn("page crashed", result.error)

    def test_drag_records_the_gesture_sequence(self):
        tools, manager, pool, clock = make_tools()
        tools.navigate("https://example.com")
        result = tools.drag(10, 20, 110, 220)
        self.assertTrue(result.ok)
        self.assertEqual(result.lease_id, "lease-1")
        self.assertGreater(result.ttl_remaining_seconds, 0)
        page = manager.get("chat-a").page
        # move to start, press, stepped move to the end, release.
        self.assertIn(("mouse_move", 10, 20, None), page.actions)
        self.assertIn(("mouse_down",), page.actions)
        self.assertIn(("mouse_move", 110, 220, 10), page.actions)
        self.assertIn(("mouse_up",), page.actions)
        # The state summary is in the reply, like every other action.
        self.assertIn("open dialogs: #modal", result.content)

    def test_drag_steps_reach_the_mouse_call(self):
        tools, manager, pool, clock = make_tools()
        tools.navigate("https://example.com")
        self.assertTrue(tools.drag(0, 0, 50, 50, steps=3).ok)
        page = manager.get("chat-a").page
        self.assertIn(("mouse_move", 50, 50, 3), page.actions)

    def test_drag_failure_is_envelope_not_raise(self):
        tools, manager, pool, clock = make_tools()
        tools.navigate("https://example.com")
        page = manager.get("chat-a").page
        page.click_raises = RuntimeError("page crashed")
        result = tools.drag(1, 2, 3, 4)
        self.assertFalse(result.ok)
        self.assertIn("page crashed", result.error)

    def test_scroll_records_wheel_event_without_pointer_move(self):
        tools, manager, pool, clock = make_tools()
        tools.navigate("https://example.com")
        result = tools.scroll(0, -120)
        self.assertTrue(result.ok)
        self.assertEqual(result.lease_id, "lease-1")
        self.assertGreater(result.ttl_remaining_seconds, 0)
        page = manager.get("chat-a").page
        self.assertIn(("wheel", 0, -120), page.actions)
        # No coordinates given: the pointer must not move first.
        self.assertNotIn("mouse_move", [a[0] for a in page.actions])
        # The state summary is in the reply, like every other action.
        self.assertIn("open dialogs: #modal", result.content)

    def test_scroll_moves_the_pointer_first_when_coords_given(self):
        tools, manager, pool, clock = make_tools()
        tools.navigate("https://example.com")
        self.assertTrue(tools.scroll(5, 100, x=300, y=400).ok)
        page = manager.get("chat-a").page
        # The move and the wheel must run back-to-back: move to (x, y),
        # then the wheel (order matters for inner panels). The summary
        # probe appended by the envelope comes after both.
        tail = [a[0] for a in page.actions[-3:]]
        self.assertEqual(tail, ["mouse_move", "wheel", "evaluate"])
        self.assertEqual(page.actions[-3][:3], ("mouse_move", 300, 400))
        self.assertEqual(page.actions[-2], ("wheel", 5, 100))

    def test_scroll_failure_is_envelope_not_raise(self):
        tools, manager, pool, clock = make_tools()
        tools.navigate("https://example.com")
        page = manager.get("chat-a").page
        page.click_raises = RuntimeError("page crashed")
        result = tools.scroll(0, 50)
        # The wheel over a dead region still fails as an envelope.
        self.assertFalse(result.ok)
        self.assertIn("page crashed", result.error)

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
