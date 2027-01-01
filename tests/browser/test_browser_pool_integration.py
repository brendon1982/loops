"""Integration test: the process pool against REAL headless Chromium.

The unit tests in ``tests/browser/test_browser_pool.py`` inject fakes at every
boundary; this module exercises the production factories end-to-end:
the pool's default ``playwright_factory`` starts a real Playwright
driver, the default ``process_factory`` launches real headless
Chromium, and ``shutdown`` tears both down.

Page content is served from a local ``http.server`` on an ephemeral
port -- never the real network. The shared fail-fast network guard
blocks non-loopback egress for the whole module (loopback to the test
server is exempt by construction of the guard).

APP_DIR is sandboxed per the ``paths_snapshot`` convention even though
the pool touches no paths: any future pool code that grows a paths
dependency must not be able to reach the real ``ralphman/data/``.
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

from ralphman.browser.pool import BrowserPool
from ralphman.tests.paths_snapshot import PathsSnapshotMixin


def _tracked_process_factory(playwright):
    """Production factory with a thin handle the test can verify.

    Playwright's ``Browser`` has no ``is_closed()`` query, so the
    wrapper records the close itself; every other call delegates to
    the real browser. The pool only ever calls ``close()`` on handles,
    so this does not alter pool behaviour.
    """
    real = playwright.chromium.launch(headless=True)

    class Tracked:
        closed = False

        def __getattr__(self, name):
            return getattr(real, name)

        def close(self, *args, **kwargs):
            self.closed = True
            return real.close(*args, **kwargs)

    return Tracked()


class _FixtureHandler(BaseHTTPRequestHandler):
    """Serves one tiny fixture page; everything else is a 404."""

    PAGE = (
        b"<html><head><title>pool-fixture</title></head>"
        b"<body><p>integration fixture</p></body></html>"
    )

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


class BrowserPoolIntegrationTest(PathsSnapshotMixin, unittest.TestCase):
    """Real launch, real navigate, real teardown -- no fakes."""

    def setUp(self):
        super().setUp()
        # Sandbox APP_DIR even though the pool itself touches no paths,
        # per the test-suite convention.
        self._tmpdir = tempfile.TemporaryDirectory(prefix="pool-integration-")
        app_dir = os.path.join(self._tmpdir.name, "app")
        os.makedirs(app_dir)
        paths.APP_DIR = app_dir
        # Local fixture server on an ephemeral loopback port.
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _FixtureHandler)
        self._server_thread = threading.Thread(
            target=self._server.serve_forever, daemon=True
        )
        self._server_thread.start()
        self._fixture_url = "http://127.0.0.1:%d/fixture.html" % (
            self._server.server_address[1],
        )

    def tearDown(self):
        self._server.shutdown()
        self._server.server_close()
        self._server_thread.join(timeout=5)
        self._tmpdir.cleanup()
        super().tearDown()

    def test_real_chromium_launch_navigate_release_shutdown(self):
        pool = BrowserPool(
            max_size=1, process_factory=_tracked_process_factory
        )
        try:
            proc = pool.acquire_process()
            self.assertEqual(pool.active_leases, 1)
            self.assertEqual(pool.pool_size(), 1)

            # Real navigation against the local fixture server.
            page = proc.new_page()
            page.goto(self._fixture_url)
            self.assertEqual(page.title(), "pool-fixture")
            self.assertIn("integration fixture", page.content())
            page.close()

            # A release returns the warm process; a later acquire
            # reuses it rather than spawning a second process.
            pool.release_process(proc)
            self.assertEqual(pool.active_leases, 0)
            reused = pool.acquire_process()
            self.assertIs(reused, proc)
            page2 = reused.new_page()
            page2.goto(self._fixture_url)
            self.assertEqual(page2.title(), "pool-fixture")
            page2.close()
            pool.release_process(reused)
        finally:
            pool.shutdown()

        # Shutdown tore everything down: processes closed, driver
        # stopped, pool empty.
        self.assertEqual(pool.pool_size(), 0)
        self.assertTrue(proc.closed)


if __name__ == "__main__":
    unittest.main()
