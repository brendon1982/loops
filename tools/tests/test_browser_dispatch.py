"""Dispatcher-level tests for the browser tool wiring.

Every registry's ``execute_tool`` (built by ``make_execute_tool``) must
route the browser tools through the tool-layer seam
(``ralphman.browser.tools.default_tools``) with the host's session
identity: chat -> ``chat_id``, loop -> the explicit ``session_id``.
The tool layer itself is faked (a fake module injected at the
``tools.support.browser_tools._tools_module`` seam), so no
Playwright, no browser, and no real network. Lease failures surface as
tool errors (``ok=False`` envelopes), never crashes.
"""

import json
import sys
import types
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401,E402

import tools.support.browser_tools as bt  # noqa: E402
from ralphman.browser.types import (  # noqa: E402
    ToolResult,
    pool_exhausted_error,
)
from tools.core.dispatch import make_execute_tool  # noqa: E402


class _Calls:
    """Records every call the dispatcher makes into the fake layer."""

    def __init__(self):
        self.calls = []


class _FakeInstance:
    """The fake ``BrowserTools`` instance: records, answers envelopes."""

    def __init__(self, calls, session_id, responses=None):
        self._calls = calls
        self._session_id = session_id
        self._responses = responses or {}

    def _record(self, method, **kwargs):
        self._calls.calls.append(
            (self._session_id, method, kwargs))
        if method in self._responses:
            return self._responses[method]
        return ToolResult(ok=True, content="fake ok",
                          lease_id="lease-1", ttl_remaining_seconds=60.0)

    def navigate(self, url):
        return self._record("navigate", url=url)

    def click(self, selector, timeout_seconds=None):
        return self._record("click", selector=selector,
                            timeout_seconds=timeout_seconds)

    def click_at(self, x, y, timeout_seconds=None):
        return self._record("click_at", x=x, y=y,
                            timeout_seconds=timeout_seconds)

    def drag(self, x1, y1, x2, y2, *, steps=10):
        return self._record("drag", x1=x1, y1=y1, x2=x2, y2=y2,
                            steps=steps)

    def scroll(self, delta_x, delta_y, x=None, y=None):
        return self._record("scroll", delta_x=delta_x, delta_y=delta_y,
                            x=x, y=y)

    def resize(self, width, height):
        return self._record("resize", width=width, height=height)

    def type_text(self, selector, text, clear_first=False):
        return self._record("type", selector=selector, text=text,
                            clear_first=clear_first)

    def press_key(self, key, element=None):
        return self._record("press_key", key=key, element=element)

    def evaluate(self, expression):
        return self._record("evaluate", expression=expression)

    def screenshot(self, full_page=False, selector=None):
        return self._record("screenshot", full_page=full_page,
                            selector=selector)

    def release(self):
        return self._record("release")

    def status(self):
        return self._record("status")


class _BrowserDispatchTestBase(unittest.TestCase):
    registry_module = None
    #: The session identity each host mapping supplies to the seam.
    host_session = None

    def setUp(self):
        self.calls = _Calls()
        self._orig_module = bt._tools_module
        self._orig_default = bt._browser_tools().default_tools \
            if bt._tools_module is None else None
        self.responses = {}
        fake = types.SimpleNamespace(
            default_tools=self._default_tools, shutdown_browser=None)
        bt._tools_module = fake
        self.execute = make_execute_tool(self.registry_module.TOOLS)

    def tearDown(self):
        bt._tools_module = self._orig_module

    def _default_tools(self, session_id):
        return _FakeInstance(self.calls, session_id, self.responses)

    def call(self, name, arguments=None, **overrides):
        kwargs = dict(
            workspace=Path("."), shell=[], shell_kind="x",
            timeout=1.0, max_output=1024,
        )
        if self.host_session is not None:
            kwargs["session_id"] = self.host_session
        kwargs.update(overrides)
        return self.execute(name, arguments or {}, **kwargs)

    def last_call(self):
        return self.calls.calls[-1]

    def names(self):
        return [spec["function"]["name"]
                for spec in self.registry_module.TOOLS]


def _assert_browser_specs(module):
    """Every browser spec is registered, JSON-serializable, well-formed."""
    expected = bt.BROWSER_TOOLS
    names = [spec["function"]["name"] for spec in module.TOOLS]
    found = expected & set(names)
    assert found == expected, (
        "%s is missing browser specs" % module.__name__)
    for spec in module.TOOLS:
        fn = spec["function"]
        if fn["name"] not in expected:
            continue
        schema = fn["parameters"]
        assert schema.get("type") == "object", fn["name"]
        assert isinstance(schema.get("properties"), dict), fn["name"]
        assert isinstance(schema.get("required", []), list), fn["name"]
        json.dumps(spec)  # every spec must be JSON-serializable


class TestBrowserSpecsRegistered(unittest.TestCase):
    def test_chat_registry(self):
        import tools.chat_support.chat_registry as mod
        _assert_browser_specs(mod)

    def test_loop_registry_v2(self):
        import tools.feature_board.loop_registry_v2 as mod
        _assert_browser_specs(mod)


class TestChatSessionMapping(_BrowserDispatchTestBase):
    import tools.chat_support.chat_registry as _mod
    registry_module = _mod
    host_session = None  # the chat host maps chat_id, not session_id

    def test_chat_id_is_the_lease_identity(self):
        out = self.call("browser_navigate", {"url": "http://x/"},
                        chat_id="chat-7")
        self.assertEqual(out.result, "fake ok")
        session, method, kwargs = self.last_call()
        self.assertEqual(session, "chat-7")
        self.assertEqual(method, "navigate")
        self.assertEqual(kwargs["url"], "http://x/")
        self.assertEqual(out.metadata["session_id"], "chat-7")
        self.assertEqual(out.metadata["lease_id"], "lease-1")
        self.assertEqual(out.metadata["ttl_remaining_seconds"], 60.0)

    def test_no_identity_means_structural_error_not_crash(self):
        out = self.call("browser_status")
        self.assertIn("not bound to a session", out.result)
        self.assertEqual(self.calls.calls, [])

    def test_explicit_session_id_wins_over_chat_id(self):
        self.call("browser_status", chat_id="chat-7",
                  session_id="session-9")
        self.assertEqual(self.last_call()[0], "session-9")

    def test_click_at_routes_coordinates_to_the_tool_layer(self):
        out = self.call("browser_click_at",
                        {"x": 120, "y": 45.5, "timeout_seconds": 2},
                        chat_id="chat-7")
        self.assertEqual(out.result, "fake ok")
        session, method, kwargs = self.last_call()
        self.assertEqual(session, "chat-7")
        self.assertEqual(method, "click_at")
        self.assertEqual(kwargs["x"], 120.0)
        self.assertEqual(kwargs["y"], 45.5)
        self.assertEqual(kwargs["timeout_seconds"], 2)

    def test_drag_routes_coordinates_and_steps_to_the_tool_layer(self):
        out = self.call("browser_drag",
                        {"x1": 10, "y1": 20, "x2": 110, "y2": 220,
                         "steps": 3},
                        chat_id="chat-7")
        self.assertEqual(out.result, "fake ok")
        session, method, kwargs = self.last_call()
        self.assertEqual(session, "chat-7")
        self.assertEqual(method, "drag")
        self.assertEqual(kwargs["x1"], 10.0)
        self.assertEqual(kwargs["y1"], 20.0)
        self.assertEqual(kwargs["x2"], 110.0)
        self.assertEqual(kwargs["y2"], 220.0)
        self.assertEqual(kwargs["steps"], 3)

    def test_drag_defaults_steps_when_absent(self):
        self.call("browser_drag",
                  {"x1": 0, "y1": 0, "x2": 1, "y2": 1},
                  chat_id="chat-7")
        self.assertEqual(self.last_call()[2]["steps"], 10)

    def test_scroll_routes_deltas_and_coords_to_the_tool_layer(self):
        out = self.call("browser_scroll",
                        {"delta_x": 5, "delta_y": -120, "x": 300,
                         "y": 400},
                        chat_id="chat-7")
        self.assertEqual(out.result, "fake ok")
        session, method, kwargs = self.last_call()
        self.assertEqual(session, "chat-7")
        self.assertEqual(method, "scroll")
        self.assertEqual(kwargs["delta_x"], 5.0)
        self.assertEqual(kwargs["delta_y"], -120.0)
        self.assertEqual(kwargs["x"], 300)
        self.assertEqual(kwargs["y"], 400)

    def test_scroll_omits_pointer_coords_when_absent(self):
        self.call("browser_scroll",
                  {"delta_x": 0, "delta_y": 100},
                  chat_id="chat-7")
        self.assertEqual(self.last_call()[2]["x"], None)
        self.assertEqual(self.last_call()[2]["y"], None)

    def test_resize_routes_dimensions_to_the_tool_layer(self):
        out = self.call("browser_resize",
                        {"width": 800, "height": 600},
                        chat_id="chat-7")
        self.assertEqual(out.result, "fake ok")
        session, method, kwargs = self.last_call()
        self.assertEqual(session, "chat-7")
        self.assertEqual(method, "resize")
        self.assertEqual(kwargs["width"], 800)
        self.assertEqual(kwargs["height"], 600)


class TestLoopSessionMapping(_BrowserDispatchTestBase):
    import tools.feature_board.loop_registry_v2 as _mod
    registry_module = _mod
    host_session = "host-42"

    def test_session_id_is_the_lease_identity(self):
        out = self.call("browser_navigate", {"url": "http://x/"})
        self.assertEqual(out.result, "fake ok")
        self.assertEqual(self.last_call()[0], "host-42")

    def test_without_session_reports_error_not_crash(self):
        out = self.call("browser_status", session_id=None)
        self.assertIn("not bound to a session", out.result)
        self.assertEqual(self.calls.calls, [])


class TestToolResultChannel(_BrowserDispatchTestBase):
    import tools.chat_support.chat_registry as _mod
    registry_module = _mod

    def test_lease_failure_surfaces_as_tool_error(self):
        self.responses["click"] = pool_exhausted_error(active_leases=3)
        out = self.call("browser_click", {"selector": "#go"},
                        chat_id="chat-7")
        self.assertIn("pool exhausted", out.result)
        self.assertTrue(out.metadata["retryable"])
        self.assertEqual(out.exit_code, None)  # no crash path

    def test_screenshot_paths_flow_through_the_result_text(self):
        self.responses["screenshot"] = ToolResult(
            ok=True,
            content='screenshot saved: data/browser-artifacts/shot.png',
            lease_id="lease-1", ttl_remaining_seconds=60.0,
            data={"path": "data/browser-artifacts/shot.png"})
        out = self.call("browser_screenshot", {"full_page": True},
                        chat_id="chat-7")
        self.assertIn("browser-artifacts/shot.png", out.result)

    def test_tool_layer_crash_is_an_error_envelope(self):
        def _boom(session_id):
            raise RuntimeError("pool init failed")
        bt._tools_module = types.SimpleNamespace(
            default_tools=_boom, shutdown_browser=None)
        out = self.call("browser_status", chat_id="chat-7")
        self.assertIn("RuntimeError: pool init failed", out.result)

    def test_unknown_browser_tool_is_not_routable(self):
        # A browser name outside the 8 specs is unknown to the
        # registry, even though dispatch has the branch.
        out = self.call("browser_nonexistent", chat_id="chat-7")
        self.assertIn("unknown tool", out.result)


if __name__ == "__main__":
    unittest.main()
