"""The twelve browser tool specs and their dispatch/label helpers.

Registered in every agent registry (chat, v2 loop). The
browser package stays registry-agnostic: it receives an opaque
``session_id`` and enforces lease ownership; the mapping from each
host's natural stable identity (chat id, goal id, feature/run
composite) onto the session id lives on the host side.

The implementations are imported lazily through :func:`_browser_tools`
so dispatch can be faked at the seam in tests and so importing the
registry never pulls in the browser layer.
"""

from __future__ import annotations

def _fn(name: str, description: str, parameters: dict) -> dict:
    return {"type": "function", "function": {"name": name,
                                             "description": description,
                                             "parameters": parameters}}


NAVIGATE_SPEC = _fn(
    "browser_navigate",
    "Navigate the session's browser to ``url``, acquiring a lease "
    "(a fresh browser context) if the session does not hold one. "
    "Every response carries the lease id and remaining TTL; the lease "
    "slides forward with activity and lapses after the TTL of "
    "inactivity unless released.",
    {"type": "object",
     "properties": {
         "url": {"type": "string",
                 "description": "The URL to load."},
     },
     "required": ["url"]})

CLICK_SPEC = _fn(
    "browser_click",
    "Click the first element matching ``selector`` on the session's "
    "active page and report the resulting page state. Requires a live "
    "lease (navigate first).",
    {"type": "object",
     "properties": {
         "selector": {"type": "string",
                      "description": "CSS selector of the element to "
                      "click."},
         "timeout_seconds": {"type": "number",
                             "description": "Optional bounded wait, in "
                             "seconds, for the element before the call "
                             "fails as a browser-action error."},
     },
     "required": ["selector"]})

CLICK_AT_SPEC = _fn(
    "browser_click_at",
    "Click at the given ``x``/``y`` viewport-relative CSS pixel "
    "coordinates on the session's active page and report the "
    "resulting page state. The agent computes the coordinates (e.g. "
    "from ``getBoundingClientRect()`` on the canvas); intended for "
    "canvas-style UIs with no meaningful sub-element selectors. "
    "Requires a live lease (navigate first).",
    {"type": "object",
     "properties": {
         "x": {"type": "number",
               "description": "Viewport-relative X coordinate, in CSS "
               "pixels."},
         "y": {"type": "number",
               "description": "Viewport-relative Y coordinate, in CSS "
               "pixels."},
         "timeout_seconds": {"type": "number",
                             "description": "Optional bounded wait, in "
                             "seconds, before the call fails as a "
                             "browser-action error."},
     },
     "required": ["x", "y"]})

DRAG_SPEC = _fn(
    "browser_drag",
    "Perform a drag gesture on the session's active page: press at "
    "``x1``/``y1``, move through ``steps`` intermediate pointermove "
    "events to ``x2``/``y2``, then release. Canvas apps that track "
    "drag deltas see the movement; intended for canvas-style UIs and "
    "custom widgets. Coordinates are viewport-relative CSS pixels "
    "(matching ``browser_click_at``). The mouse calls are non-waiting "
    "(they take no timeout). Requires a live lease (navigate first).",
    {"type": "object",
     "properties": {
         "x1": {"type": "number",
                "description": "Viewport-relative X of the drag start, "
                "in CSS pixels."},
         "y1": {"type": "number",
                "description": "Viewport-relative Y of the drag start, "
                "in CSS pixels."},
         "x2": {"type": "number",
                "description": "Viewport-relative X of the drag end, "
                "in CSS pixels."},
         "y2": {"type": "number",
                "description": "Viewport-relative Y of the drag end, "
                "in CSS pixels."},
         "steps": {"type": "number",
                   "description": "Number of interpolated pointermove "
                   "events between start and end (default 10)."},
     },
     "required": ["x1", "y1", "x2", "y2"]})

SCROLL_SPEC = _fn(
    "browser_scroll",
    "Scroll the session's active page by dispatching a real wheel "
    "event via ``page.mouse.wheel``. Wheel listeners drive standard "
    "scrollable regions (the main page and inner scrollable panels); "
    "a drag gesture (``browser_drag``) emits pointer events those "
    "regions ignore, so this is the only way to scroll. Sign "
    "convention (Playwright's): positive ``delta_y`` scrolls content "
    "down/forward (as if the wheel were turned toward you); positive "
    "``delta_x`` scrolls right. Coordinates are viewport-relative "
    "CSS pixels (matching ``browser_click_at``): optional ``x``/``y`` "
    "position the pointer first so the wheel lands over the intended "
    "inner scrollable region; default is the current pointer "
    "position. The wheel call is non-waiting (it takes no timeout). "
    "After scrolling, previously computed coordinates shift — "
    "recompute rects with ``browser_evaluate`` before clicking. "
    "Requires a live lease (navigate first).",
    {"type": "object",
     "properties": {
         "delta_x": {"type": "number",
                     "description": "Pixels to scroll horizontally "
                     "(positive scrolls right)."},
         "delta_y": {"type": "number",
                     "description": "Pixels to scroll vertically "
                     "(positive scrolls content down/forward)."},
         "x": {"type": "number",
               "description": "Optional viewport-relative X to move "
               "the pointer to before the wheel event, in CSS "
               "pixels; default is the current pointer position."},
         "y": {"type": "number",
               "description": "Optional viewport-relative Y to move "
               "the pointer to before the wheel event, in CSS "
               "pixels; default is the current pointer position."},
     },
     "required": ["delta_x", "delta_y"]})

RESIZE_SPEC = _fn(
    "browser_resize",
    "Resize the session's active page viewport to the given ``width`` "
    "and ``height`` in CSS pixels (Playwright's ``set_viewport_size``) "
    "and report the applied size. Coordinates for "
    "``browser_click_at``/``browser_drag`` are viewport-relative, so "
    "they shift with the resize — recompute rects with "
    "``browser_evaluate`` after resizing. Requires a live lease "
    "(navigate first).",
    {"type": "object",
     "properties": {
         "width": {"type": "integer",
                   "description": "New viewport width, in CSS pixels "
                   "(positive integer)."},
         "height": {"type": "integer",
                    "description": "New viewport height, in CSS pixels "
                    "(positive integer)."},
     },
     "required": ["width", "height"]})

TYPE_SPEC = _fn(
    "browser_type",
    "Type ``text`` into the first element matching ``selector`` on the "
    "session's active page and report the resulting page state. "
    "Requires a live lease (navigate first).",
    {"type": "object",
     "properties": {
         "selector": {"type": "string",
                      "description": "CSS selector of the input "
                      "element."},
         "text": {"type": "string",
                  "description": "The text to type."},
         "clear_first": {"type": "boolean",
                         "description": "When true, clear the field's "
                         "contents before typing."},
     },
     "required": ["selector", "text"]})

PRESS_KEY_SPEC = _fn(
    "browser_press_key",
    "Send a key press (e.g. ``Enter``, ``Tab``, ``Escape``) to the "
    "session's active page, optionally focusing ``element`` first. "
    "Requires a live lease (navigate first).",
    {"type": "object",
     "properties": {
         "key": {"type": "string",
                 "description": "The key name to press."},
         "element": {"type": "string",
                     "description": "Optional CSS selector to focus "
                     "before pressing the key."},
     },
     "required": ["key"]})

EVALUATE_SPEC = _fn(
    "browser_evaluate",
    "Evaluate a JavaScript ``expression`` in the session's active page "
    "and report the serialized result plus the page state. Requires a "
    "live lease (navigate first).",
    {"type": "object",
     "properties": {
         "expression": {"type": "string",
                        "description": "The JavaScript expression to "
                        "evaluate."},
     },
     "required": ["expression"]})

SCREENSHOT_SPEC = _fn(
    "browser_screenshot",
    "Capture the session's active page (or ``selector``) as a PNG "
    "artifact and report the file path. The path is readable by the "
    "``read_image`` tool. Requires a live lease (navigate first).",
    {"type": "object",
     "properties": {
         "full_page": {"type": "boolean",
                       "description": "When true, capture the whole "
                       "scrollable page."},
         "selector": {"type": "string",
                      "description": "Optional CSS selector; narrows "
                      "the capture to that element."},
     },
     "required": []})

RELEASE_SPEC = _fn(
    "browser_release",
    "Release the session's lease: the browser context is closed and "
    "its process returned to the pool. Idempotent — releasing with no "
    "live lease is a no-op success.",
    {"type": "object", "properties": {}, "required": []})

STATUS_SPEC = _fn(
    "browser_status",
    "Report the session's lease state: whether a lease is held, its "
    "id and remaining TTL, and the active page's url/title. Never "
    "requires a live lease. Check this at the start of work — a lease "
    "from earlier work may still be held.",
    {"type": "object", "properties": {}, "required": []})

#: The browser tool specs, in the order the registries append them.
BROWSER_TOOL_SPECS = [NAVIGATE_SPEC, CLICK_SPEC, CLICK_AT_SPEC, DRAG_SPEC,
                      SCROLL_SPEC, RESIZE_SPEC, TYPE_SPEC, PRESS_KEY_SPEC,
                      EVALUATE_SPEC, SCREENSHOT_SPEC, RELEASE_SPEC,
                      STATUS_SPEC]

#: The browser tool names, for dispatch/metadata routing.
BROWSER_TOOLS = frozenset(spec["function"]["name"]
                          for spec in BROWSER_TOOL_SPECS)

_tools_module = None


def _browser_tools():
    """The lazily imported browser tools module (test seam)."""
    global _tools_module
    if _tools_module is None:
        import ralphman.browser.tools as tools_module
        _tools_module = tools_module
    return _tools_module


def _browser_outcome(name: str, arguments: dict,
                     session_id: str | None) -> object:
    """One browser tool call through the envelope, as a ToolOutcome.

    The host's ``session_id`` (already mapped by the host engine) is
    the lease identity; without one the call reports an error instead
    of falling back to a shared default — ownership is structural.
    Failures inside the browser layer are already envelopes (the tool
    contract delivers errors via ``ok=False``), but the import and the
    call are guarded so nothing escapes as a crash.
    """
    from tools.core.outcome import ToolOutcome

    def _error(text: str) -> ToolOutcome:
        return ToolOutcome(
            result=text, exit_code=None, duration_s=0.0,
            timed_out=False, command=name,
            metadata={"tool": name, "session_id": session_id})

    if session_id is None:
        return _error(
            "error: browser tools are not bound to a session in this "
            "context (no session id was supplied by the host)")
    try:
        tools = _browser_tools()
        instance = tools.default_tools(session_id)
        result = _invoke(instance, name, arguments)
    except Exception as exc:  # noqa: BLE001 - never escape a tool
        return _error("error: %s: %s" % (type(exc).__name__, exc))
    text = result.content if result.ok else (result.error or result.content)
    if result.ok:
        return ToolOutcome(
            result=text, exit_code=None, duration_s=0.0, timed_out=False,
            command=name,
            metadata={"tool": name, "session_id": session_id,
                      "lease_id": result.lease_id,
                      "ttl_remaining_seconds": result.ttl_remaining_seconds})
    return ToolOutcome(
        result=text, exit_code=None, duration_s=0.0, timed_out=False,
        command=name,
        metadata={"tool": name, "session_id": session_id,
                  "lease_id": result.lease_id,
                  "retryable": result.retryable})


def _invoke(instance, name: str, arguments: dict):
    """Route one tool name to its :class:`BrowserTools` method."""
    if name == "browser_navigate":
        return instance.navigate(str(arguments.get("url", "")))
    if name == "browser_click":
        return instance.click(str(arguments.get("selector", "")),
                              timeout_seconds=arguments.get("timeout_seconds"))
    if name == "browser_click_at":
        return instance.click_at(float(arguments["x"]), float(arguments["y"]),
                                 timeout_seconds=arguments.get("timeout_seconds"))
    if name == "browser_drag":
        return instance.drag(
            float(arguments["x1"]), float(arguments["y1"]),
            float(arguments["x2"]), float(arguments["y2"]),
            steps=int(arguments.get("steps", 10)))
    if name == "browser_scroll":
        return instance.scroll(
            float(arguments["delta_x"]), float(arguments["delta_y"]),
            x=arguments.get("x"), y=arguments.get("y"))
    if name == "browser_resize":
        return instance.resize(int(arguments["width"]),
                               int(arguments["height"]))
    if name == "browser_type":
        return instance.type_text(
            str(arguments.get("selector", "")),
            str(arguments.get("text", "")),
            clear_first=bool(arguments.get("clear_first", False)))
    if name == "browser_press_key":
        return instance.press_key(str(arguments.get("key", "")),
                                  element=arguments.get("element"))
    if name == "browser_evaluate":
        return instance.evaluate(str(arguments.get("expression", "")))
    if name == "browser_screenshot":
        return instance.screenshot(
            full_page=bool(arguments.get("full_page", False)),
            selector=arguments.get("selector"))
    if name == "browser_release":
        return instance.release()
    if name == "browser_status":
        return instance.status()
    raise ValueError("unknown browser tool: %r" % (name,))


def browser_label(name: str, arguments: dict) -> str:
    """A human-readable label naming the target of a browser call."""
    if name == "browser_navigate":
        return "browser_navigate %s" % (arguments.get("url", ""))
    if name in ("browser_click", "browser_type"):
        return "%s %s" % (name, arguments.get("selector", ""))
    if name == "browser_click_at":
        return "browser_click_at (%s, %s)" % (arguments.get("x", "?"),
                                              arguments.get("y", "?"))
    if name == "browser_drag":
        return "browser_drag (%s, %s) -> (%s, %s)" % (
            arguments.get("x1", "?"), arguments.get("y1", "?"),
            arguments.get("x2", "?"), arguments.get("y2", "?"))
    if name == "browser_scroll":
        return "browser_scroll (%s, %s)" % (arguments.get("delta_x", "?"),
                                            arguments.get("delta_y", "?"))
    if name == "browser_resize":
        return "browser_resize (%s, %s)" % (arguments.get("width", "?"),
                                            arguments.get("height", "?"))
    if name == "browser_press_key":
        return "browser_press_key %s" % (arguments.get("key", ""))
    if name == "browser_evaluate":
        expression = str(arguments.get("expression", ""))
        return "browser_evaluate %s" % (expression[:60])
    if name == "browser_screenshot":
        selector = arguments.get("selector")
        return ("browser_screenshot %s" % selector) if selector \
            else "browser_screenshot"
    return name
