"""Integration test: the browser tools against REAL headless Chromium.

The unit tests in ``tests/browser/test_browser_tools.py`` inject a fake
session/page layer at every boundary; this module drives the production
path end-to-end with no fakes: a real :class:`BrowserTools` over a real
:class:`~ralphman.browser.pool.BrowserPool` and
:class:`~ralphman.browser.session.SessionManager`, walking the whole
agent loop -- navigate -> click -> type -> press_key -> evaluate ->
screenshot -> release -- against a local fixture page.

The fixture page is served by ``http.server`` on an ephemeral loopback
port -- never the real network. The shared fail-fast network guard
blocks non-loopback egress for the whole module (loopback to the test
server is exempt by construction of the guard). APP_DIR is sandboxed
per the ``paths_snapshot`` convention, and the artifact base is a
temp dir, so nothing touches ``ralphman/data``.

The fixture's behaviour is wired so each step of the loop is observable
on the page itself:

* the button is visible -- the click test asserts visibility;
* typing + pressing Enter runs a submit handler that writes the typed
  text into a status node -- evaluate reads it back;
* pressing Enter while focused in the input opens a ``<dialog>`` modal
  (native Escape handling makes a keyboard-driven Escape untestable);
  the next screenshot is taken with the modal on screen, and the DOM
  summary sees it.
"""

from __future__ import annotations

import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
for _p in (os.path.join(_ROOT, "src", "ralphman"),
           os.path.join(_ROOT, "src", "ralphman", "tests")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

# Fail-fast network guard: block non-loopback egress for this module.
from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import ralphman.paths  # noqa: E402
paths = ralphman.paths  # noqa: F811

from ralphman.browser.pool import BrowserPool  # noqa: E402
from ralphman.browser.session import SessionManager  # noqa: E402
from ralphman.browser.tools import BrowserTools  # noqa: E402
from ralphman.tests.paths_snapshot import PathsSnapshotMixin  # noqa: E402


class _FixtureHandler(BaseHTTPRequestHandler):
    """Serves the fixture page; everything else is a 404."""

    PAGE = b"""<!doctype html>
<html><head><title>tools-fixture</title></head>
<body>
  <h1 id="heading">tools fixture</h1>
  <button id="btn">press me</button>
  <input id="search" type="text">
  <p id="status"></p>
  <dialog id="modal">modal body</dialog>
  <script>
    const typed = [];
    document.getElementById('btn').addEventListener('click', () => {
      document.getElementById('status').textContent = 'clicked';
    });
    document.getElementById('search').addEventListener('keydown', (e) => {
      if (e.key === 'Enter') {
        const v = e.target.value;
        document.getElementById('status').textContent = 'submitted:' + v;
        typed.push(v);
        document.getElementById('modal').showModal();
      }
    });
  </script>
</body></html>
"""

    def do_GET(self):  # noqa: N802 - http.server naming
        if self.path == "/fixture.html":
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(self.PAGE)))
            self.end_headers()
            self.wfile.write(self.PAGE)
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, *args):  # keep the test output quiet
        pass


class BrowserToolsIntegrationTest(PathsSnapshotMixin, unittest.TestCase):
    """The full agent loop against a real browser and a local fixture."""

    def setUp(self):
        super().setUp()
        self._tmpdir = tempfile.TemporaryDirectory(prefix="tools-integration-")
        app_dir = os.path.join(self._tmpdir.name, "app")
        os.makedirs(app_dir)
        paths.APP_DIR = app_dir
        # Artifacts land in the temp dir, never in the real data dir.
        self.artifact_base = os.path.join(self._tmpdir.name, "artifacts")
        # Local fixture server on an ephemeral loopback port.
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _FixtureHandler)
        self._server_thread = threading.Thread(
            target=self._server.serve_forever, daemon=True
        )
        self._server_thread.start()
        self.fixture_url = "http://127.0.0.1:%d/fixture.html" % (
            self._server.server_address[1],
        )
        self._pool = BrowserPool(max_size=1)
        manager = SessionManager(self._pool, ttl_seconds=120.0)
        self.tools = BrowserTools(
            manager, "integration-chat", artifact_base=self.artifact_base,
        )

    def tearDown(self):
        self.tools.release()
        self._pool.shutdown()
        self._server.shutdown()
        self._server.server_close()
        self._server_thread.join(timeout=5)
        self._tmpdir.cleanup()
        super().tearDown()

    def test_full_agent_loop_against_real_browser(self):
        # -- navigate: implicit acquire; title + final URL + lease info.
        nav = self.tools.navigate(self.fixture_url)
        self.assertTrue(nav.ok, nav.error)
        self.assertIn("tools-fixture", nav.content)
        self.assertEqual(nav.data["title"], "tools-fixture")
        self.assertEqual(nav.data["final_url"], self.fixture_url)
        self.assertIsNotNone(nav.lease_id)
        self.assertGreater(nav.ttl_remaining_seconds, 0)

        # -- click: the button is visible on the fresh page.
        clicked = self.tools.click("#btn")
        self.assertTrue(clicked.ok, clicked.error)
        self.assertIn("page state", clicked.content)
        self.assertNotIn("open dialogs", clicked.content)  # no modal yet

        # -- type: fills the search input.
        typed = self.tools.type_text("#search", "hello tools")
        self.assertTrue(typed.ok, typed.error)

        # -- press_key: Enter submits; the fixture echoes the text.
        submitted = self.tools.press_key("Enter")
        self.assertTrue(submitted.ok, submitted.error)

        # -- evaluate: the submit handler ran and wrote its marker.
        status = self.tools.evaluate("document.getElementById('status').textContent")
        self.assertTrue(status.ok, status.error)
        self.assertIn("submitted:hello tools", status.content)

        # -- press_key again: Enter raises the modal; the DOM summary
        # sees the open dialog.
        escape = self.tools.press_key("Enter")
        self.assertTrue(escape.ok, escape.error)
        self.assertIn("open dialogs", escape.content)
        self.assertIn("modal", escape.content)

        # -- screenshot: a real PNG on disk under the per-lease dir.
        shot = self.tools.screenshot()
        self.assertTrue(shot.ok, shot.error)
        path = shot.data["path"]
        self.assertTrue(os.path.isfile(path))
        self.assertGreater(shot.data["bytes"], 5000)  # non-trivial render
        self.assertEqual(
            os.path.dirname(path),
            os.path.join(self.artifact_base, shot.lease_id),
        )
        with open(path, "rb") as handle:
            self.assertEqual(handle.read(8), b"\x89PNG\r\n\x1a\n")

        # -- status while the lease is live.
        state = self.tools.status()
        self.assertTrue(state.ok)
        self.assertIn(self.fixture_url, state.content)
        self.assertIn("tools-fixture", state.content)

        # -- release: context closed, process returned; idempotent after.
        released = self.tools.release()
        self.assertTrue(released.ok, released.error)
        self.assertEqual(self._pool.active_leases, 0)
        self.assertTrue(self.tools.release().ok)


if __name__ == "__main__":
    unittest.main()
