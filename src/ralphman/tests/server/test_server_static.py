#!/usr/bin/env python3
"""Unit tests for the RalphMan server's static/index serving: the
``server_support.index_render._render_index()`` partial assembly and the HTTP-level
Cache-Control headers plus assembled-page responses served by
``RalphManHandler``.

Split out of the former ``test_server.py``. The shared harness lives in
``server_helpers.py``.

Run with:  python -m unittest ralphman.tests.server.test_server_static -v
"""

import json
import os
import shutil
import tempfile
import threading
import unittest
import urllib.request

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# The tree root hosts the shared helper modules; the per-file
# discover run only puts this subfolder on sys.path.
from server_helpers import (  # noqa: F401
    TEST_POLL_INTERVAL,
    index_render,
    paths,
    server,
)
from paths_snapshot import (  # noqa: F401
    PathsSnapshotMixin,
)
from ralphman.settings.store import SettingsStore  # noqa: E402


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
        with open(template_path, encoding="utf-8") as fh:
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
        with open(template_path, encoding="utf-8") as fh:
            template = fh.read()
        try:
            with open(template_path, "w", encoding="utf-8") as fh:
                fh.write(template + "\n<!-- partial: ../server.py -->\n")
            with self.assertRaises(ValueError):
                index_render._render_index()
        finally:
            with open(template_path, "w", encoding="utf-8") as fh:
                fh.write(template)


class AppConfigInjectionTest(PathsSnapshotMixin, unittest.TestCase):
    """The assembled workspace page carries the injected app config.

    The client-facing config is injected at page assembly (index_render),
    NOT fetched at boot: the first paint must render with the
    configured settings. The injected script calls the named setter
    seam (``setAppConfig`` in static/js/config.js) with the config
    dict. Each test sandboxes the settings store over a temp dir so the
    real ``ralphman/data/`` is never read or written.
    """

    def setUp(self):
        super().setUp()
        self.tmpdir = tempfile.mkdtemp()
        # Repoint ONLY the settings store at a temp-dir file. No
        # paths.configure() here: it would migrate a throwaway chat
        # catalogue per test (the db-template guardrail's subject),
        # and this suite exercises no database — only the settings
        # file read by index_render. PathsSnapshotMixin restores the
        # slot in tearDown.
        paths.settings_store = SettingsStore(
            path=os.path.join(self.tmpdir, "settings.json"))

    def tearDown(self):
        super().tearDown()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _write_settings(self, data):
        with open(paths.settings_store.path, "w", encoding="utf-8") as fh:
            json.dump(data, fh)

    def test_page_injects_the_default_config_via_the_setter(self):
        html = index_render._render_index().decode("utf-8")
        self.assertIn('<script>setAppConfig({"dateFormat": ""});</script>', html)
        self.assertNotIn(index_render.APP_CONFIG_MARKER, html)

    def test_injected_script_runs_after_config_js_defines_the_setter(self):
        # Ordering invariant: the inline setAppConfig() call must appear
        # AFTER the config.js script tag (which defines the setter) and
        # BEFORE any module that reads the config (format.js is the
        # first: its formatDate reads getDateFormat). A regression back
        # to a head marker throws "setAppConfig is not defined" on
        # every page load and silently falls back to defaults.
        html = index_render._render_index().decode("utf-8")
        config_tag = html.index('<script src="js/config.js"></script>')
        injected_tag = html.index('<script>setAppConfig(')
        first_consumer = html.index('<script src="js/format.js"></script>')
        self.assertLess(config_tag, injected_tag)
        self.assertLess(injected_tag, first_consumer)

    def test_page_injects_a_configured_format(self):
        self._write_settings({"dateFormat": "iso"})
        html = index_render._render_index().decode("utf-8")
        self.assertIn('<script>setAppConfig({"dateFormat": "iso"});</script>', html)

    def test_injected_config_is_a_json_dict_of_client_keys(self):
        self._write_settings({"dateFormat": "iso"})
        html = index_render._render_index().decode("utf-8")
        marker = '<script>setAppConfig('
        payload = html.split(marker, 1)[1].split(");</script>", 1)[0]
        self.assertEqual(json.loads(payload), {"dateFormat": "iso"})

    def test_corrupt_settings_file_falls_back_to_the_default(self):
        with open(paths.settings_store.path, "w", encoding="utf-8") as fh:
            fh.write("{ broken json")
        html = index_render._render_index().decode("utf-8")
        self.assertIn('<script>setAppConfig({"dateFormat": ""});</script>', html)

    def test_control_plane_skeleton_carries_no_injection(self):
        html = index_render._render_index(
            "control_plane.html").decode("utf-8")
        self.assertNotIn("setAppConfig", html)
        self.assertNotIn(index_render.APP_CONFIG_MARKER, html)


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
        with open(template_path, encoding="utf-8") as fh:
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
        with open(template_path, encoding="utf-8") as fh:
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


if __name__ == "__main__":
    unittest.main()
