#!/usr/bin/env python3
"""Unit tests for the RalphMan server's static/index serving: the
``index_render._render_index()`` partial assembly and the HTTP-level
Cache-Control headers plus assembled-page responses served by
``RalphManHandler``.

Split out of the former ``test_server.py``. The shared harness lives in
``server_helpers.py``.

Run with:  python -m unittest ralphman.tests.test_server_static -v
"""

import os
import threading
import unittest
import urllib.request

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from server_helpers import (  # noqa: F401
    TEST_POLL_INTERVAL,
    index_render,
    paths,
    server,
)


class IndexRenderTest(unittest.TestCase):
    """_render_index() must assemble the page from skeleton + partials."""

    def test_render_assembles_partials_without_markers(self):
        data = index_render._render_index().decode("utf-8")
        self.assertNotIn("<!-- partial:", data)
        for needle in ('id="board-view"', 'id="chat-thread"',
                       '<confirm-dialog', 'id="run-list"'):
            self.assertIn(needle, data)
        self.assertTrue(data.startswith("<!DOCTYPE html>"))
        self.assertTrue(data.rstrip().endswith("</html>"))

    def test_missing_partial_raises(self):
        template_path = os.path.join(paths.STATIC_DIR, "index.html")
        with open(template_path, "r", encoding="utf-8") as fh:
            template = fh.read()
        try:
            with open(template_path, "w", encoding="utf-8") as fh:
                fh.write(template + "\n<!-- partial: does-not-exist.html -->\n")
            with self.assertRaises(OSError):
                index_render._render_index()
        finally:
            with open(template_path, "w", encoding="utf-8") as fh:
                fh.write(template)

    def test_traversal_in_partial_name_raises(self):
        template_path = os.path.join(paths.STATIC_DIR, "index.html")
        with open(template_path, "r", encoding="utf-8") as fh:
            template = fh.read()
        try:
            with open(template_path, "w", encoding="utf-8") as fh:
                fh.write(template + "\n<!-- partial: ../server.py -->\n")
            with self.assertRaises(ValueError):
                index_render._render_index()
        finally:
            with open(template_path, "w", encoding="utf-8") as fh:
                fh.write(template)


class StaticCacheControlTest(unittest.TestCase):
    """Static file responses must carry a Cache-Control header so fixed
    assets are not served from a stale browser cache."""

    @classmethod
    def setUpClass(cls):
        cls.httpd = server.RalphManServer(
            ("127.0.0.1", 0), server.RalphManHandler)
        # A small ``poll_interval`` keeps ``shutdown()`` responsive; the
        # 0.5s default would charge this class a flat half-second on
        # teardown. See ``test_board_api.py`` for the full rationale.
        cls.thread = threading.Thread(
            target=cls.httpd.serve_forever,
            kwargs={"poll_interval": TEST_POLL_INTERVAL},
            daemon=True)
        cls.thread.start()
        cls.base = "http://127.0.0.1:%d" % cls.httpd.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(timeout=5)

    def test_static_response_has_cache_control_header(self):
        with urllib.request.urlopen(self.base + "/index.html") as resp:
            self.assertEqual(resp.status, 200)
            self.assertEqual(resp.headers.get("Cache-Control"), "no-cache")

    def test_static_asset_response_has_cache_control_header(self):
        with urllib.request.urlopen(self.base + "/css/base.css") as resp:
            self.assertEqual(resp.status, 200)
            self.assertEqual(resp.headers.get("Cache-Control"), "no-cache")

    def test_root_returns_assembled_page_without_markers(self):
        with urllib.request.urlopen(self.base + "/") as resp:
            self.assertEqual(resp.status, 200)
            self.assertEqual(resp.headers.get("Content-Type"),
                             "text/html; charset=utf-8")
            self.assertEqual(resp.headers.get("Cache-Control"), "no-cache")
            body = resp.read().decode("utf-8")
        self.assertNotIn("<!-- partial:", body)
        for needle in ('id="board-view"', 'id="chat-thread"',
                       '<confirm-dialog'):
            self.assertIn(needle, body)

    def test_index_html_returns_assembled_page(self):
        with urllib.request.urlopen(self.base + "/index.html") as resp:
            self.assertEqual(resp.status, 200)
            body = resp.read().decode("utf-8")
        self.assertNotIn("<!-- partial:", body)
        self.assertIn('id="board-view"', body)

    def test_missing_partial_yields_500(self):
        template_path = os.path.join(paths.STATIC_DIR, "index.html")
        with open(template_path, "r", encoding="utf-8") as fh:
            template = fh.read()
        try:
            with open(template_path, "w", encoding="utf-8") as fh:
                fh.write(template + "\n<!-- partial: does-not-exist.html -->\n")
            try:
                urllib.request.urlopen(self.base + "/")
                self.fail("expected HTTP 500")
            except urllib.error.HTTPError as exc:
                self.assertEqual(exc.code, 500)
        finally:
            with open(template_path, "w", encoding="utf-8") as fh:
                fh.write(template)

    def test_traversal_in_partial_name_yields_500(self):
        template_path = os.path.join(paths.STATIC_DIR, "index.html")
        with open(template_path, "r", encoding="utf-8") as fh:
            template = fh.read()
        try:
            with open(template_path, "w", encoding="utf-8") as fh:
                fh.write(template + "\n<!-- partial: ../server.py -->\n")
            try:
                urllib.request.urlopen(self.base + "/")
                self.fail("expected HTTP 500")
            except urllib.error.HTTPError as exc:
                self.assertEqual(exc.code, 500)
        finally:
            with open(template_path, "w", encoding="utf-8") as fh:
                fh.write(template)


class PrototypeShellTest(unittest.TestCase):
    """/prototype and /prototype/index.html serve the assembled prototype
    shell: sidebar + daisyUI layout, vendor assets linked, no partial
    markers left in the output."""

    @classmethod
    def setUpClass(cls):
        cls.httpd = server.RalphManServer(
            ("127.0.0.1", 0), server.RalphManHandler)
        cls.thread = threading.Thread(
            target=cls.httpd.serve_forever,
            kwargs={"poll_interval": TEST_POLL_INTERVAL},
            daemon=True)
        cls.thread.start()
        cls.base = "http://127.0.0.1:%d" % cls.httpd.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(timeout=5)

    def _get(self, path):
        with urllib.request.urlopen(self.base + path) as resp:
            return resp.status, resp.headers, resp.read().decode("utf-8")

    def test_prototype_routes_serve_assembled_shell(self):
        for path in ("/prototype", "/prototype/index.html"):
            status, headers, body = self._get(path)
            self.assertEqual(status, 200)
            self.assertEqual(headers.get("Content-Type"),
                             "text/html; charset=utf-8")
            self.assertEqual(headers.get("Cache-Control"), "no-cache")
            self.assertNotIn("<!-- partial:", body)
            self.assertTrue(body.startswith("<!DOCTYPE html>"))
            self.assertTrue(body.rstrip().endswith("</html>"))
            # daisyUI shell: drawer sidebar with a single Chat menu item.
            self.assertIn("drawer", body)
            self.assertIn("menu", body)
            self.assertIn("Chat", body)
            # Vendored assets linked with root-absolute paths.
            self.assertIn('/js/vendor/tailwind.js', body)
            self.assertIn('/css/vendor/daisyui.css', body)
            self.assertIn('/css/vendor/daisyui-themes.css', body)
            # The prototype must not pull in the main SPA's stylesheets.
            for spa_css in ("css/base.css", "css/layout.css",
                            "css/chat.css"):
                self.assertNotIn(spa_css, body)

    def test_prototype_vendor_assets_are_served(self):
        for path in ("/js/vendor/tailwind.js", "/css/vendor/daisyui.css",
                     "/css/vendor/daisyui-themes.css"):
            status, _headers, _body = self._get(path)
            self.assertEqual(status, 200)

    def test_prototype_render_uses_its_own_partials(self):
        data = index_render._render_index("prototype/index.html",
                                          "prototype/partials").decode("utf-8")
        self.assertNotIn("<!-- partial:", data)
        self.assertIn("Chat", data)

    def test_missing_prototype_partial_yields_500(self):
        proto_dir = os.path.join(paths.STATIC_DIR, "prototype")
        template_path = os.path.join(proto_dir, "index.html")
        # Capture the original content up front, in memory: a sibling
        # `.bak` file would itself be reachable via the static fallthrough
        # (e.g. /prototype/index.html.bak).
        with open(template_path, "r", encoding="utf-8") as fh:
            original = fh.read()
        try:
            with open(template_path, "w", encoding="utf-8") as fh:
                fh.write("<!-- partial: does-not-exist.html -->\n")
            try:
                urllib.request.urlopen(self.base + "/prototype")
                self.fail("expected HTTP 500")
            except urllib.error.HTTPError as exc:
                self.assertEqual(exc.code, 500)
        finally:
            # Restored before anything else: a mid-test crash must not
            # leave the shared template clobbered.
            with open(template_path, "w", encoding="utf-8") as fh:
                fh.write(original)

    def test_prototype_page_renders_chat_view(self):
        _status, _headers, body = self._get("/prototype")
        # daisyUI chat components for the message list.
        self.assertIn('id="prototype-chat-messages"', body)
        self.assertIn("chat", body)
        # Composer: textarea + send button.
        self.assertIn('id="prototype-chat-composer"', body)
        self.assertIn("textarea", body)
        self.assertIn("btn", body)
        # The prototype-scoped script is linked, and the main SPA's
        # own js/ directory is not pulled in — except the shared
        # markdown pipeline (js/markdown.js), which the prototype is
        # allowed to reuse read-only.
        self.assertIn('/prototype/chat.js', body)
        non_vendor_js = body.replace('/js/vendor/', '').replace('/js/markdown.js', '')
        self.assertNotIn('src="/js/', non_vendor_js)

    def test_prototype_chat_js_is_served(self):
        status, headers, body = self._get("/prototype/chat.js")
        self.assertEqual(status, 200)
        self.assertIn("javascript", headers.get("Content-Type", ""))
        # Mock data lives in the script, not on any API surface.
        self.assertIn("prototype-chat-messages", body)


if __name__ == "__main__":
    unittest.main()
