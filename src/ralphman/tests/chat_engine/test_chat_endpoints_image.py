#!/usr/bin/env python3
"""Unit tests for the guarded image routes.

Covers ``GET /api/chat-image`` (the workspace-agnostic variant the loop
log surfaces use: paths resolve against the server's own workspace
root) and ``GET /api/chats/<id>/image`` (the chat-scoped variant: the
chat's ``scoped_root`` when it holds, else the server default). Both
run the ``read_image`` tool's exact guard
(:mod:`tools.file_tools.read_image_guard`), so the tests assert the
same verdicts the tool produces: a workspace escape is a 400, a
non-image file is a 400, an oversize file is a 400, a missing file is
a 404 (the best-effort "file no longer available" case the client
renders gracefully), and success returns the raw bytes with the image
mime.

The HTTP handler is a real ThreadingHTTPServer (``ChatEndpointsTest``
base); the chat store and ``paths.ROOT_DIR`` resolve through the
per-test temp-dir sandbox.

Run with:  python -m unittest discover -s ralphman/tests/chat_engine
           -t ralphman/tests/chat_engine -p test_chat_endpoints_image.py -v
"""

import json
import os
import sys
import unittest
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# Importing the helper first sets up sys.path for the ralphman modules.
from ralphman.shared import chat_store_guard, network_guard  # noqa: E402


def setUpModule():
    """Install both per-module guards (network + chat-store flush)."""
    network_guard.setUpModule()
    chat_store_guard.setUpModule()


def tearDownModule():
    """Uninstall both per-module guards; the store guard reports leaks."""
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()

from chat_endpoints_helpers import ChatEndpointsTest, _request  # noqa: F401
from ralphman.migrations import chat_migrations  # noqa: E402,F401  (registers the schemas)
import ralphman.paths  # noqa: E402,F401
paths = ralphman.paths  # noqa: F811

#: The tiny PNG every success case writes (same bytes the read_image
#: integration fixtures use).
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


def _raw_request(url):
    """GET `url`; returns ``(status, bytes_body, content_type)``.

    The image routes answer with raw bytes (not JSON), so the shared
    ``_request`` helper does not fit: this one keeps the body raw and
    reports the Content-Type header.
    """
    try:
        with urllib.request.urlopen(url, timeout=10) as resp:
            return resp.status, resp.read(), resp.headers.get("Content-Type")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(), exc.headers.get("Content-Type")


class ChatImageEndpointsTest(ChatEndpointsTest):

    def setUp(self):
        super().setUp()
        self.store = paths.get_chat_store()
        self.chat_id = self.store.create_chat("A")["id"]
        # The per-test workspace root (the server default the
        # workspace-agnostic route resolves against).
        self.workspace = os.path.abspath(paths.ROOT_DIR)
        os.makedirs(os.path.join(self.workspace, "pics"), exist_ok=True)
        self._write_png(os.path.join(self.workspace, "pics", "a.png"), PNG)

    def tearDown(self):
        super().tearDown()

    def _write_png(self, path, data):
        with open(path, "wb") as fh:
            fh.write(data)

    # -- workspace-agnostic route: /api/chat-image -------------------------

    def test_serves_image_bytes_with_the_image_mime(self):
        from urllib.parse import quote
        url = self.base + "/api/chat-image?path=" + quote("pics/a.png")
        status, body, mime = _raw_request(url)
        self.assertEqual(status, 200)
        self.assertEqual(body, PNG)
        self.assertEqual(mime, "image/png")

    def test_missing_file_is_a_404_json(self):
        from urllib.parse import quote
        url = self.base + "/api/chat-image?path=" + quote("pics/gone.png")
        status, body, _mime = _raw_request(url)
        self.assertEqual(status, 404)
        self.assertIn("error", json.loads(body.decode("utf-8")))

    def test_missing_path_parameter_is_a_400(self):
        status, body, _mime = _raw_request(self.base + "/api/chat-image")
        self.assertEqual(status, 400)
        self.assertIn("path", json.loads(body.decode("utf-8")).get(
            "error", "").lower())

    def test_escaping_path_is_a_400(self):
        # A path outside the workspace root (and outside the
        # browser-artifacts exemption) is refused by the guard.
        from urllib.parse import quote
        outside = os.path.join(os.path.dirname(self.workspace), "secret.png")
        self._write_png(outside, PNG)
        self.addCleanup(lambda: os.path.exists(outside) and os.remove(outside))
        url = self.base + "/api/chat-image?path=" + quote("../secret.png")
        status, body, _mime = _raw_request(url)
        self.assertEqual(status, 400)
        self.assertIn("escapes", json.loads(body.decode("utf-8")).get(
            "error", ""))

    def test_non_image_file_is_a_400(self):
        from urllib.parse import quote
        text_path = os.path.join(self.workspace, "pics", "a.txt")
        with open(text_path, "w", encoding="utf-8") as fh:
            fh.write("not an image")
        url = self.base + "/api/chat-image?path=" + quote("pics/a.txt")
        status, body, _mime = _raw_request(url)
        self.assertEqual(status, 400)
        self.assertIn("not an image", json.loads(body.decode("utf-8")).get(
            "error", ""))

    def test_oversize_file_is_a_400(self):
        from urllib.parse import quote
        # The default cap is 10 MB; write past it.
        big = os.path.join(self.workspace, "pics", "big.png")
        self._write_png(big, PNG + b"\x00" * (10 * 1024 * 1024 + 1))
        self.addCleanup(lambda: os.path.exists(big) and os.remove(big))
        url = self.base + "/api/chat-image?path=" + quote("pics/big.png")
        status, body, _mime = _raw_request(url)
        self.assertEqual(status, 400)
        self.assertIn("exceeds", json.loads(body.decode("utf-8")).get(
            "error", ""))

    # -- chat-scoped route: /api/chats/<id>/image ---------------------------

    def test_chat_route_serves_from_the_server_workspace(self):
        from urllib.parse import quote
        url = (self.base + "/api/chats/%s/image?path=" % self.chat_id
               + quote("pics/a.png"))
        status, body, mime = _raw_request(url)
        self.assertEqual(status, 200)
        self.assertEqual(body, PNG)
        self.assertEqual(mime, "image/png")

    def test_chat_route_prefers_the_chat_scope(self):
        import tempfile
        scoped = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(scoped,
                                                            ignore_errors=True))
        pics = os.path.join(scoped, "pics")
        os.makedirs(pics, exist_ok=True)
        self._write_png(os.path.join(pics, "a.png"), PNG)
        self.store.set_scoped_root(self.chat_id, scoped)
        from urllib.parse import quote
        url = (self.base + "/api/chats/%s/image?path=" % self.chat_id
               + quote("pics/a.png"))
        status, body, mime = _raw_request(url)
        self.assertEqual(status, 200)
        self.assertEqual(body, PNG)
        self.assertEqual(mime, "image/png")

    def test_chat_route_falls_back_when_the_scope_is_stale(self):
        import tempfile
        stale = os.path.join(tempfile.mkdtemp(), "deleted-dir")
        self.store.set_scoped_root(self.chat_id, stale)
        from urllib.parse import quote
        url = (self.base + "/api/chats/%s/image?path=" % self.chat_id
               + quote("pics/a.png"))
        status, body, mime = _raw_request(url)
        # The scope directory no longer exists: the server default
        # wins, so the server-workspace file still serves.
        self.assertEqual(status, 200)
        self.assertEqual(body, PNG)

    def test_unknown_chat_is_a_404(self):
        from urllib.parse import quote
        url = (self.base + "/api/chats/nope/image?path="
               + quote("pics/a.png"))
        status, body, _mime = _raw_request(url)
        self.assertEqual(status, 404)
        self.assertIn("error", json.loads(body.decode("utf-8")))


if __name__ == "__main__":
    unittest.main()
