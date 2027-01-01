"""Integration test: the session manager against REAL headless Chromium.

The unit tests in ``tests/browser/test_browser_session.py`` inject fakes at
every boundary; this module exercises the production path end-to-end:
a real :class:`~ralphman.browser.pool.BrowserPool` launches real
Chromium, and :class:`~ralphman.browser.session.SessionManager` hands
out real browser contexts on it.

The load-bearing assertion is the context isolation guarantee: two
leases held by different chats never share a context, so a cookie set
in one chat's session is invisible to the other.

Page content is served from a local ``http.server`` on an ephemeral
port -- never the real network. The shared fail-fast network guard
blocks non-loopback egress for the whole module (loopback to the test
server is exempt by construction of the guard). APP_DIR is sandboxed
per the ``paths_snapshot`` convention.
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
from ralphman.tests.paths_snapshot import PathsSnapshotMixin  # noqa: E402


class _FixtureHandler(BaseHTTPRequestHandler):
    """Serves one tiny fixture page; everything else is a 404."""

    PAGE = (
        b"<html><head><title>session-fixture</title></head>"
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


class BrowserSessionIntegrationTest(PathsSnapshotMixin, unittest.TestCase):
    """Real launch, real contexts, real cookie isolation -- no fakes."""

    def setUp(self):
        super().setUp()
        self._tmpdir = tempfile.TemporaryDirectory(prefix="session-integration-")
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
        self._pool = BrowserPool(max_size=2)
        self.manager = SessionManager(self._pool, ttl_seconds=60.0)

    def tearDown(self):
        self.manager.reap_expired()
        for chat_id in self.manager.active_chats():
            self.manager.release(chat_id)
        self._pool.shutdown()
        self._server.shutdown()
        self._server.server_close()
        self._server_thread.join(timeout=5)
        self._tmpdir.cleanup()
        super().tearDown()

    def _open_fixture_page(self, lease):
        page = lease.context.new_page()
        page.goto(self._fixture_url)
        self.assertEqual(page.title(), "session-fixture")
        return page

    def test_lifecycle_acquire_release_and_pool_recycling(self):
        lease = self.manager.acquire("chat-a")
        self.assertEqual(lease.chat_id, "chat-a")
        self.assertGreater(self.manager.ttl_remaining("chat-a"), 0)
        self.assertEqual(self._pool.active_leases, 1)

        page = self._open_fixture_page(lease)
        page.close()

        self.assertTrue(self.manager.release("chat-a"))
        self.assertIsNone(lease.context)  # context closed by the manager
        self.assertEqual(self._pool.active_leases, 0)
        # The warm process went back to the pool, not shut down: the
        # next acquire reuses it instead of launching a new browser.
        pool_size_before = self._pool.pool_size()
        lease_b = self.manager.acquire("chat-b")
        self.assertEqual(self._pool.pool_size(), pool_size_before)
        self._open_fixture_page(lease_b).close()

    def test_context_isolation_cookies_invisible_across_chats(self):
        lease_a = self.manager.acquire("chat-a")
        lease_b = self.manager.acquire("chat-b")
        self.assertIsNot(lease_a.context, lease_b.context)

        page_a = self._open_fixture_page(lease_a)
        page_b = self._open_fixture_page(lease_b)
        try:
            page_a.evaluate("document.cookie = 'session=secret-a; path=/'")
            self.assertIn("session=secret-a", page_a.evaluate("document.cookie"))
            # The other chat's context must not see the cookie: contexts
            # are the isolation boundary, and both pages loaded the same
            # origin.
            self.assertNotIn("session", page_b.evaluate("document.cookie"))
        finally:
            page_a.close()
            page_b.close()

    def test_expiry_and_reaper_release_processes(self):
        manager = SessionManager(self._pool, ttl_seconds=0.05)
        lease = manager.acquire("chat-a")
        self._open_fixture_page(lease).close()
        # Let real time lapse past the tiny TTL, then reap.
        import time as _time

        _time.sleep(0.1)
        self.assertEqual(manager.reap_expired(), 1)
        self.assertEqual(self._pool.active_leases, 0)
        self.assertEqual(manager.active_chats(), [])


if __name__ == "__main__":
    unittest.main()
