#!/usr/bin/env python3
"""Tests for the instance-identity status surface (ralphman/status_api.py
plus the ``GET /api/status`` route) and the fail-fast port-in-use
error in ``server.main()``.

N instances run side by side, so each must be able to say which
workspace directory and data dir it serves and on which port it
listened. The route test boots a real test server against sandboxed
paths; the port-error test drives ``main()`` with a server class whose
constructor raises, mirroring the FakeServer pattern in
``test_server_configure.py``.

Run with:  python -m unittest ralphman.tests.server.test_server_status -v
"""

import io
import json
import logging
import os
import shutil
import signal
import sys
import tempfile
import threading
import unittest
import urllib.request
from contextlib import redirect_stderr
from unittest import mock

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

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# The tree root hosts the shared helper modules; the per-file
# discover run only puts this subfolder on sys.path.
from server_helpers import (  # noqa: E402
    TEST_POLL_INTERVAL,
    logging_setup,
    paths,
    processes,
    server,
)
from db_template import PathsTemplateMixin  # noqa: E402
from paths_snapshot import (  # noqa: E402
    PATH_ATTRS,
    snapshot_paths,
    restore_paths,
)
import ralphman.scheduler_service as scheduler_service  # noqa: E402
import ralphman.status_api  # noqa: E402
status_api = ralphman.status_api  # noqa: F811


class _Noop:
    """Stand-in for every scheduler-service component: no-op calls.

    ``main()`` recovers/starts the scheduler, coordinator, exporter and
    every consumer through the ``scheduler_service`` getters; the
    port-error test replaces them with no-ops so no real component (and
    no production database) is touched before the bind fails.
    """

    def __getattr__(self, name):
        return lambda *args, **kwargs: None


class StatusApiTest(unittest.TestCase):
    """The identity dict reads ``paths`` at request time."""

    def setUp(self):
        self._saved = snapshot_paths()

    def tearDown(self):
        restore_paths(self._saved)

    def test_reports_workspace_data_instance_host_and_port(self):
        paths.ROOT_DIR = os.path.join(os.sep, "srv", "ws-root")
        paths.DATA_DIR = os.path.join(os.sep, "srv", "ws-data")
        paths.INSTANCE = "beta"

        class FakeServer:
            bound_host = "127.0.0.1"
            bound_port = 8123

        status = status_api.instance_status(FakeServer())
        self.assertEqual(status["workspace_directory"],
                         os.path.abspath(paths.ROOT_DIR))
        self.assertEqual(status["data_directory"],
                         os.path.abspath(paths.DATA_DIR))
        self.assertEqual(status["instance"], "beta")
        self.assertEqual(status["host"], "127.0.0.1")
        self.assertEqual(status["port"], 8123)

    def test_reports_control_plane_url_when_configured(self):
        # ``server.py`` stashes the ``--control-plane-url`` value on the
        # server object; the status dict reads it at request time.
        class FakeServer:
            bound_host = "127.0.0.1"
            bound_port = 8123
            control_plane_url = "http://127.0.0.1:8100/api/workspaces/xyz"

        status = status_api.instance_status(FakeServer())
        self.assertEqual(status["control_plane"],
                         "http://127.0.0.1:8100/api/workspaces/xyz")

    def test_control_plane_key_is_none_when_unset(self):
        # A server carrying no recorded control-plane URL (or no server
        # object at all) reports ``None`` — the key is always present.
        class FakeServer:
            bound_host = "127.0.0.1"
            bound_port = 8123

        self.assertIsNone(status_api.instance_status(FakeServer())["control_plane"])
        self.assertIsNone(status_api.instance_status(None)["control_plane"])

    def test_falls_back_to_server_address_tuple(self):
        # A plain stdlib server (or a test server) carries no recorded
        # bound address; the stdlib's own ``server_address`` wins.
        class StdlibServer:
            server_address = ("0.0.0.0", 9000)

        status = status_api.instance_status(StdlibServer())
        self.assertEqual(status["host"], "0.0.0.0")
        self.assertEqual(status["port"], 9000)

    def test_missing_server_yields_null_address_but_keeps_identity(self):
        status = status_api.instance_status(None)
        self.assertIsNone(status["host"])
        self.assertIsNone(status["port"])
        self.assertIn("workspace_directory", status)
        self.assertIn("data_directory", status)


class StatusEndpointTest(PathsTemplateMixin, unittest.TestCase):
    """GET /api/status answers over real HTTP from the running server."""

    @classmethod
    def setUpClass(cls):
        # Class-level board template for the shared harness (see
        # ``db_template.PathsTemplateMixin``); must run before any test.
        super().setUpClass()
        cls._saved = snapshot_paths()
        cls.tmpdir = tempfile.mkdtemp()
        # Sandbox every path the endpoint reports before the server
        # boots, so nothing resolves against the real data dir. The
        # harness runs ``paths.configure()`` and swaps in a store
        # opened over a copy of the pre-migrated template, so no
        # per-test migration run happens. ``configure_paths`` is an
        # instance method (the per-test copy lives on the instance),
        # so it runs through a throwaway mixin instance here.
        cls._configured_by = StatusEndpointTest()
        cls._configured_by._board_copy_dir = tempfile.mkdtemp(
            prefix="test-", dir=cls._template_tmpdir)
        cls._configured_by._board_copy_path = os.path.join(
            cls._configured_by._board_copy_dir, "board.db")
        shutil.copyfile(cls._template_path,
                        cls._configured_by._board_copy_path)
        cls._configured_by.configure_paths(
            paths,
            root=os.path.join(cls.tmpdir, "ws"),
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

    def test_status_endpoint_reports_instance_identity(self):
        with urllib.request.urlopen(self.base + "/api/status") as resp:
            self.assertEqual(resp.status, 200)
            body = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(body["workspace_directory"],
                         os.path.abspath(paths.ROOT_DIR))
        self.assertEqual(body["data_directory"],
                         os.path.abspath(paths.DATA_DIR))
        self.assertEqual(body["instance"], "alpha")
        self.assertEqual(body["host"], "127.0.0.1")
        self.assertEqual(body["port"], self.httpd.server_address[1])
        self.assertTrue(os.path.isabs(body["workspace_directory"]))
        self.assertTrue(os.path.isabs(body["data_directory"]))


class PortInUseMessageTest(unittest.TestCase):
    """The bind-failure message names the address and points at --port."""

    def test_message_names_port_host_and_the_flag(self):
        message = status_api.port_in_use_message("0.0.0.0", 8000)
        self.assertIn("8000", message)
        self.assertIn("0.0.0.0", message)
        self.assertIn("--port", message)


class MainPortInUseTest(unittest.TestCase):
    """main() must fail fast with the clear message on a bind error.

    Mirrors the FakeServer harness of ``test_server_configure.py``:
    the server class is swapped for one whose constructor raises, so
    ``main()`` exercises its OSError path without a real socket.
    """

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self._saved = snapshot_paths()
        self._orig_serve = server.RalphManServer
        self._orig_shutdown = processes.shutdown_all
        self._orig_sigterm = signal.getsignal(signal.SIGTERM)
        self._orig_handlers = list(logging.getLogger().handlers)
        self._orig_level = logging.getLogger().level
        self._orig_configured = logging_setup._configured
        logging_setup.reset_logging()

    def tearDown(self):
        for handler in list(logging.getLogger().handlers):
            if handler not in self._orig_handlers:
                try:
                    handler.close()
                except Exception:  # noqa: BLE001 - best-effort cleanup
                    pass
        root = logging.getLogger()
        for handler in list(root.handlers):
            root.removeHandler(handler)
        for handler in self._orig_handlers:
            root.addHandler(handler)
        root.setLevel(self._orig_level)
        logging_setup._configured = self._orig_configured
        if paths.chat_store is not None:
            paths.chat_store.close()
        restore_paths(self._saved)
        server.RalphManServer = self._orig_serve
        processes.shutdown_all = self._orig_shutdown
        signal.signal(signal.SIGTERM, self._orig_sigterm)
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _run_main_with_bind_failure(self):
        class BindFailServer:
            def __init__(self, address, handler):
                raise OSError(10048, "address already in use")

            def serve_forever(self):
                raise AssertionError("must never serve")

        server.RalphManServer = BindFailServer
        processes.shutdown_all = lambda: None
        noop = _Noop()
        patches = [
            mock.patch.object(
                scheduler_service, name, lambda: noop)
            for name in ("get_scheduler", "get_coordinator",
                         "get_log_exporter", "get_watch_dispatcher",
                         "get_chat_consumer", "get_card_link_consumer",
                         "get_health_aggregator")
        ] + [
            mock.patch.object(scheduler_service, name, lambda: None)
            for name in ("start_watchdog", "run_watchdog_pass",
                         "run_stuck_chat_sweep")
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        old_argv = sys.argv
        sys.argv = ["server.py", "--root", self.tmpdir,
                    "--data-dir", os.path.join(self.tmpdir, "data")]
        stderr = io.StringIO()
        try:
            with redirect_stderr(stderr):
                code = server.main()
        finally:
            sys.argv = old_argv
        return code, stderr.getvalue()

    def test_taken_port_yields_clear_message_and_exit_code(self):
        code, err = self._run_main_with_bind_failure()
        self.assertEqual(code, 1)
        self.assertIn("already in use", err)
        self.assertIn("--port", err)
        # The default port is named when no --port flag was passed.
        self.assertIn("8000", err)


if __name__ == "__main__":
    unittest.main()
