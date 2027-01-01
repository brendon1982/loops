#!/usr/bin/env python3
"""Endpoint test for ``GET /api/tool-icons``.

Covers the catalog response shape and that it reflects the tool
registries. Follows the ``test_skills_api.py`` harness pattern: a real
``ThreadingHTTPServer`` over ``RalphManHandler`` with a sandboxed data
dir (the route itself is registry-sourced and touches no paths).

Run with:  python -m unittest ralphman.tests.server.test_tool_icons_api -v
"""

import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.request

# Shared test bootstrap: the sanctioned path setup.
from ralphman.testing import bootstrap  # noqa: F401
from ralphman.shared import chat_store_guard, network_guard


def setUpModule():
    network_guard.setUpModule()
    chat_store_guard.setUpModule()


def tearDownModule():
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()

from ralphman.tests.server_helpers import (
    TEST_POLL_INTERVAL,
    paths,
    server,
)
from ralphman.tests.db_template import PathsTemplateMixin
from ralphman.tests.paths_snapshot import (
    snapshot_paths,
    restore_paths,
)
from tools.support.tool_icons import (
    registered_tool_names,
    tool_icon_catalog,
)


class ToolIconsApiTest(PathsTemplateMixin, unittest.TestCase):
    """``GET /api/tool-icons`` over real HTTP, sandboxed data dir."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._saved = snapshot_paths()
        cls.tmpdir = tempfile.mkdtemp()
        # Sandbox through the shared template helper (runs
        # ``paths.configure`` over a copy of the pre-migrated board
        # template) before the server boots, like test_skills_api.py.
        cls._configured_by = ToolIconsApiTest()
        cls._configured_by._board_copy_dir = tempfile.mkdtemp(
            prefix="test-", dir=cls._template_tmpdir)
        cls._configured_by._board_copy_path = os.path.join(
            cls._configured_by._board_copy_dir, "board.db")
        shutil.copyfile(cls._template_path,
                        cls._configured_by._board_copy_path)
        cls._configured_by.configure_paths(
            paths,
            root=cls.tmpdir,
            instance="alpha",
            data_dir=os.path.join(cls.tmpdir, "data"))
        cls.httpd = server.RalphManServer(
            ("127.0.0.1", 0), server.RalphManHandler)
        cls.httpd.bound_host, cls.httpd.bound_port = \
            cls.httpd.server_address
        cls.thread = threading.Thread(
            target=cls.httpd.serve_forever,
            kwargs={"poll_interval": TEST_POLL_INTERVAL},
            daemon=True)
        cls.thread.start()
        cls.base = "http://127.0.0.1:%d" % cls.httpd.server_address[1]

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(timeout=5)
        if paths.chat_store is not None:
            paths.chat_store.close()
        restore_paths(cls._saved)
        shutil.rmtree(cls._configured_by._board_copy_dir,
                      ignore_errors=True)
        shutil.rmtree(cls.tmpdir, ignore_errors=True)

    def _get_json(self, path):
        with urllib.request.urlopen(self.base + path) as resp:
            self.assertEqual(resp.status, 200)
            return json.loads(resp.read().decode("utf-8"))

    def test_catalog_shape_and_registry_reflection(self):
        payload = self._get_json("/api/tool-icons")
        self.assertEqual(set(payload), {"icons"})
        icons = payload["icons"]
        # The key set is exactly the registries' names.
        self.assertEqual(set(icons), registered_tool_names())
        # Every value matches the registry-sourced catalog.
        self.assertEqual(icons, tool_icon_catalog())
        # A deliberate icon ships (regression: an all-default catalog
        # would pass a shape-only assertion).
        self.assertNotEqual(icons["run_command"], "\U0001f527")
        for name, icon in icons.items():
            self.assertIsInstance(icon, str, name)
            self.assertTrue(icon, name)


if __name__ == "__main__":
    unittest.main()
