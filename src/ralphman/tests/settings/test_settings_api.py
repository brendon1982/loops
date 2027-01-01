#!/usr/bin/env python3
"""Endpoint tests for ``GET /api/settings``.

The payload carries the current settings merged over the built-in
defaults plus a ``defaults`` key holding the bare built-in defaults
(the client's Settings screen drives its modified-marker baselines
from it). These tests prove the ``defaults`` key is present, matches
``default_settings()``, and — after saving different values — still
reports the built-in defaults rather than the saved values.

Follows the ``test_skills_api.py`` harness pattern: a real
``ThreadingHTTPServer`` over ``RalphManHandler`` with sandboxed
``paths`` (temp root + data dir), so nothing touches the real
``ralphman/data/``.

Run with:  python -m unittest ralphman.tests.settings.test_settings_api -v
"""

import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.request

# Per-module guards (network + chat-store flush), installed below.
from ralphman.shared import chat_store_guard, network_guard  # noqa: E402


def setUpModule():
    """Install both per-module guards (network + chat-store flush)."""
    network_guard.setUpModule()
    chat_store_guard.setUpModule()


def tearDownModule():
    """Uninstall both per-module guards; the store guard reports leaks."""
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                ".."))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from server_helpers import (  # noqa: E402
    TEST_POLL_INTERVAL,
    paths,
    server,
)
from db_template import PathsTemplateMixin  # noqa: E402
from paths_snapshot import (  # noqa: E402
    snapshot_paths,
    restore_paths,
)
import ralphman.settings as settings_pkg  # noqa: E402
settings = settings_pkg  # noqa: F811  # noqa: E402


class SettingsApiTest(PathsTemplateMixin, unittest.TestCase):
    """``GET /api/settings`` settings + defaults payload over real HTTP."""

    @classmethod
    def setUpClass(cls):
        # Class-level board template for the shared harness (see
        # ``db_template.PathsTemplateMixin``); must run before any test.
        super().setUpClass()
        cls._saved = snapshot_paths()
        cls._saved_root_dir = paths.ROOT_DIR
        cls.tmpdir = tempfile.mkdtemp()
        # Sandbox every path before the server boots: the workspace
        # root is the temp dir itself, the data dir keeps settings out
        # of the real data directory. ``configure_paths`` runs
        # ``paths.configure()`` and swaps in a store opened over a copy
        # of the pre-migrated template; it is an instance method (the
        # per-test copy lives on the instance), so it runs through a
        # throwaway mixin instance here.
        cls._configured_by = SettingsApiTest()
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
        # ``restore_paths`` resets ROOT_DIR to its import-time value;
        # put the sandbox root back before the temp dir is removed.
        paths.ROOT_DIR = cls._saved_root_dir
        shutil.rmtree(cls._configured_by._board_copy_dir,
                      ignore_errors=True)
        shutil.rmtree(cls.tmpdir, ignore_errors=True)

    # -- helpers ---------------------------------------------------------

    def _get_json(self, path):
        with urllib.request.urlopen(self.base + path) as resp:
            self.assertEqual(resp.status, 200)
            return json.loads(resp.read().decode("utf-8"))

    def _post_settings(self, body):
        request = urllib.request.Request(
            self.base + "/api/settings",
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST")
        with urllib.request.urlopen(request) as resp:
            self.assertEqual(resp.status, 200)
            return json.loads(resp.read().decode("utf-8"))

    # -- tests -----------------------------------------------------------

    def setUp(self):
        super().setUp()
        # The settings file is shared by every test in the class; start
        # each test from a clean slate (missing file -> defaults).
        # Use the live store's path (re-resolved by ``configure()`` to
        # the sandbox data dir), not ``settings_path()`` (which anchors
        # at the import-time module location).
        if os.path.exists(paths.settings_store.path):
            os.remove(paths.settings_store.path)

    def test_payload_has_settings_and_defaults_keys(self):
        payload = self._get_json("/api/settings")
        self.assertIn("settings", payload)
        self.assertIn("defaults", payload)

    def test_defaults_are_the_built_in_defaults(self):
        payload = self._get_json("/api/settings")
        self.assertEqual(payload["defaults"], settings_pkg.default_settings())

    def test_settings_are_current_values_merged_over_defaults(self):
        payload = self._get_json("/api/settings")
        # ``settings`` keeps the historical shape: the current values.
        self.assertIsInstance(payload["settings"], dict)
        self.assertEqual(payload["settings"]["maxIterations"],
                         payload["defaults"]["maxIterations"])

    def test_defaults_stay_built_in_after_saving_different_values(self):
        self._post_settings({"maxIterations": 7,
                             "searchSkipDirs": ["build"]})
        saved = self._get_json("/api/settings")
        # The saved values show up under ``settings``...
        self.assertEqual(saved["settings"]["maxIterations"], 7)
        self.assertEqual(saved["settings"]["searchSkipDirs"],
                         ["build"])
        # ...while ``defaults`` still reports what a fresh install
        # would have — the baseline the modified markers compare
        # against.
        built_in = settings_pkg.default_settings()
        self.assertEqual(saved["defaults"]["maxIterations"],
                         built_in["maxIterations"])
        self.assertEqual(saved["defaults"]["searchSkipDirs"],
                         built_in["searchSkipDirs"])
        self.assertNotEqual(saved["settings"]["maxIterations"],
                            saved["defaults"]["maxIterations"])


if __name__ == "__main__":
    unittest.main()
