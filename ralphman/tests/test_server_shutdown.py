#!/usr/bin/env python3
"""Unit tests for the RalphMan server shutdown behaviour: cached SQLite
connections closed by ``shutdown_all()``/``configure()``, the SIGTERM +
atexit backstop installed by ``install_shutdown_handlers()``, and the
settings endpoint's per-instance settings file.

Split out of the former ``test_server.py``. The shared harness lives in
``server_helpers.py``.

Run with:  python -m unittest ralphman.tests.test_server_shutdown -v
"""

import atexit
import os
import shutil
import signal
import tempfile
import threading
import time
import unittest

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from server_helpers import (  # noqa: F401
    _PATH_ATTRS,
    paths,
    processes,
    server,
)


class SettingsEndpointTest(unittest.TestCase):
    """get_settings()/save_settings() must use the instance settings file."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self._orig = {name: getattr(paths, name) for name in _PATH_ATTRS}

    def tearDown(self):
        for name, value in self._orig.items():
            setattr(server, name, value)
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_save_then_get_uses_instance_file(self):
        data_dir = os.path.join(self.tmpdir, "data")
        path = os.path.join(data_dir, "settings-beta.json")
        paths.configure(root=self.tmpdir, instance="beta", data_dir=data_dir)
        saved = server.save_settings({"maxSteps": 11})
        self.assertEqual(saved["maxSteps"], 11)
        self.assertTrue(os.path.isfile(path))
        self.assertEqual(server.get_settings()["maxSteps"], 11)

    def test_instances_keep_separate_settings(self):
        data_dir = os.path.join(self.tmpdir, "data")
        alpha_path = os.path.join(data_dir, "settings-alpha.json")
        beta_path = os.path.join(data_dir, "settings-beta.json")
        paths.configure(root=self.tmpdir, instance="alpha", data_dir=data_dir)
        server.save_settings({"maxSteps": 3})
        paths.configure(root=self.tmpdir, instance="beta", data_dir=data_dir)
        self.assertEqual(server.get_settings()["maxSteps"], 250)  # default
        server.save_settings({"maxSteps": 4})
        self.assertEqual(server.get_settings()["maxSteps"], 4)
        paths.configure(root=self.tmpdir, instance="alpha", data_dir=data_dir)
        self.assertEqual(server.get_settings()["maxSteps"], 3)
        self.assertTrue(os.path.isfile(alpha_path))
        self.assertTrue(os.path.isfile(beta_path))

    def test_review_pipeline_roundtrips_through_the_server(self):
        data_dir = os.path.join(self.tmpdir, "data")
        paths.configure(root=self.tmpdir, data_dir=data_dir)
        pipeline = [{"name": "code", "systemPrompt": "be terse"}]
        saved = server.save_settings({"reviewPipeline": pipeline,
                                      "maxPipelineRounds": 2})
        # Validation normalises steps (adds the empty default model).
        self.assertEqual(saved["reviewPipeline"], [
            {"name": "code", "systemPrompt": "be terse", "model": ""}])
        self.assertEqual(saved["maxPipelineRounds"], 2)
        self.assertEqual(server.get_settings()["reviewPipeline"],
                         saved["reviewPipeline"])
        self.assertEqual(server.get_settings()["maxPipelineRounds"], 2)


class ChatStoreShutdownTest(unittest.TestCase):
    """shutdown_all() and configure() must close cached SQLite connections."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self._orig = {name: getattr(paths, name) for name in _PATH_ATTRS}
        self._orig_read_pid = processes._read_pid
        self._orig_read_loop_pid = processes._read_loop_pid
        processes._feeder_process = None
        processes._read_pid = lambda: None
        processes._read_loop_pid = lambda: None
        self._orig_shutdown_done = processes._shutdown_done
        processes._shutdown_done = False

    def tearDown(self):
        for name, value in self._orig.items():
            setattr(paths, name, value)
        processes._read_pid = self._orig_read_pid
        processes._read_loop_pid = self._orig_read_loop_pid
        processes._feeder_process = None
        processes._shutdown_done = self._orig_shutdown_done
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _make_store_with_open_connection(self):
        """Configure a store, create a chat and cache its connection."""
        paths.configure(root=self.tmpdir,
                         data_dir=os.path.join(self.tmpdir, "data"))
        store = paths.chat_store
        chat = store.create_chat("shutdown test")
        store.add_message(chat["id"], "user", "hello")
        self.assertIn(chat["id"], store._chat_connections)
        return store, chat["id"]

    def test_shutdown_all_closes_cached_connections(self):
        store, chat_id = self._make_store_with_open_connection()
        conn = store._chat_connections[chat_id]
        processes.shutdown_all()
        self.assertEqual(store._chat_connections, {})
        with self.assertRaises(Exception):
            conn.execute("SELECT 1")

    def test_shutdown_all_twice_is_safe(self):
        # shutdown_all() is idempotent — the signal path, the
        # finally block and the atexit backstop can all reach it; the
        # second call must be a no-op that raises nothing.
        store, chat_id = self._make_store_with_open_connection()
        processes.shutdown_all()
        self.assertEqual(store._chat_connections, {})
        processes.shutdown_all()  # must not raise

    def test_configure_twice_closes_first_store_connections(self):
        first_store, chat_id = self._make_store_with_open_connection()
        first_conn = first_store._chat_connections[chat_id]
        paths.configure(root=self.tmpdir,
                         data_dir=os.path.join(self.tmpdir, "data"))
        self.assertIsNot(paths.chat_store, first_store)
        self.assertEqual(first_store._chat_connections, {})
        with self.assertRaises(Exception):
            first_conn.execute("SELECT 1")


class ShutdownHandlersTest(unittest.TestCase):
    """install_shutdown_handlers() must register SIGTERM + atexit backstop."""

    def setUp(self):
        self._orig_sigterm = signal.getsignal(signal.SIGTERM)
        self._orig_atexit = atexit._ncallbacks()

    def tearDown(self):
        signal.signal(signal.SIGTERM, self._orig_sigterm)
        # Drop the backstop so it does not fire at interpreter exit
        # during the test run (atexit has no public unregister API).
        atexit._clear()

    def test_sigterm_handler_is_installed(self):
        server.install_shutdown_handlers()
        self.assertIsNot(signal.getsignal(signal.SIGTERM), self._orig_sigterm)

    def test_sigterm_handler_raises_systemexit(self):
        server.install_shutdown_handlers()
        handler = signal.getsignal(signal.SIGTERM)
        with self.assertRaises(SystemExit):
            handler(signal.SIGTERM, None)

    def test_atexit_backstop_is_registered(self):
        server.install_shutdown_handlers()
        self.assertGreater(atexit._ncallbacks(), self._orig_atexit)

    def test_serve_forever_blocks_after_handler_installation(self):
        # Regression test for the startup bug: install_shutdown_handlers()
        # used to call server.shutdown() eagerly, which stopped
        # serve_forever() the instant it started and the server exited
        # within milliseconds. Installing the handlers must NOT stop the
        # server: serve_forever() must keep blocking until someone calls
        # shutdown() explicitly.
        httpd = server.ThreadingHTTPServer(("127.0.0.1", 0),
                                           server.RalphManHandler)
        thread = threading.Thread(target=httpd.serve_forever,
                                  daemon=True)
        thread.start()
        try:
            server.install_shutdown_handlers()
            time.sleep(0.2)
            self.assertTrue(thread.is_alive(),
                            "serve_forever() stopped after installing "
                            "shutdown handlers — the server would exit "
                            "immediately on startup")
        finally:
            httpd.shutdown()
            thread.join(timeout=5)
            httpd.server_close()
            self.assertFalse(thread.is_alive())


if __name__ == "__main__":
    unittest.main()
