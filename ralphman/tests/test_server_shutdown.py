#!/usr/bin/env python3
"""Unit tests for the RalphMan server shutdown behaviour: cached SQLite
connections closed by ``shutdown_all()``/``configure()``, the SIGTERM +
atexit backstop installed by ``install_shutdown_handlers()``, and the
settings endpoint's per-instance settings file.

Split out of the former ``test_server.py``. The shared harness lives in
``server_helpers.py``.

DB-template classification (per test):
* ``SettingsEndpointTemplateTest`` — ``configure()`` is incidental setup
  for the settings endpoint (the subject is save/get round-tripping);
  converted to ``PathsTemplateMixin``. ``template_journal_mode = None``
  keeps the no-seam (WAL) behaviour the module has always had.
* ``SettingsEndpointTest.test_instances_keep_separate_settings`` — the
  repeated ``configure()`` sequence with different instances *is* the
  subject; left un-templated.
* ``ChatStoreShutdownTemplateTest`` — ``configure()`` is incidental setup
  for the shutdown path; converted (WAL default kept, as above).
* ``ChatStoreShutdownTest`` — the reconfigure-closes-the-first-store
  test asserts on ``configure()``'s own store lifecycle (the second
  ``configure()`` is the subject); un-templated.
* ``ShutdownHandlersTest`` — builds no databases at all (signal handlers,
  atexit, a live HTTP server); nothing to template.

Run with:  python -m unittest ralphman.tests.test_server_shutdown -v
"""

import atexit
import os
import shutil
import sys
import signal
import tempfile
import threading
import time
import unittest

# Per-module guards (network + chat-store flush), installed below.
from shared import chat_store_guard, network_guard  # noqa: E402


def setUpModule():
    """Install both per-module guards (network + chat-store flush)."""
    network_guard.setUpModule()
    chat_store_guard.setUpModule()


def tearDownModule():
    """Uninstall both per-module guards; the store guard reports leaks."""
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()


from server_helpers import (  # noqa: F401
    _PATH_ATTRS,
    paths,
    processes,
    server,
)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from db_template import PathsTemplateMixin  # noqa: E402


class SettingsEndpointTemplateTest(PathsTemplateMixin, unittest.TestCase):
    """get_settings()/save_settings() round-trips (configure incidental).

    The board store comes from a template copy; the shutdown-free
    settings path exercises the same ``paths`` wiring otherwise. The
    module has always configured without the journal seam, so keep the
    production WAL default here.
    """

    template_journal_mode = None

    def setUp(self):
        super().setUp()
        self.tmpdir = tempfile.mkdtemp()
        self._orig = {name: getattr(paths, name) for name in _PATH_ATTRS}

    def tearDown(self):
        # ``configure()`` built a chat store for the sandboxed data dir
        # (incidental to the settings path); close it now before the
        # temp dir goes away so its flush-timer thread cannot outlive
        # the test.
        if paths.chat_store is not None:
            paths.chat_store.close()
        for name, value in self._orig.items():
            setattr(paths, name, value)
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_save_then_get_uses_instance_file(self):
        data_dir = os.path.join(self.tmpdir, "data")
        path = os.path.join(data_dir, "settings-beta.json")
        self.configure_paths(paths, root=self.tmpdir, data_dir=data_dir,
                             instance="beta")
        saved = server.save_settings({"maxSteps": 11})
        self.assertEqual(saved["maxSteps"], 11)
        self.assertTrue(os.path.isfile(path))
        self.assertEqual(server.get_settings()["maxSteps"], 11)

    def test_review_pipeline_roundtrips_through_the_server(self):
        data_dir = os.path.join(self.tmpdir, "data")
        self.configure_paths(paths, root=self.tmpdir, data_dir=data_dir)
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


class SettingsEndpointTest(unittest.TestCase):
    """The repeated-configure() instance sequence is the subject here.

    ``configure()`` runs for real, twice per test, with different
    instances: un-templated by design (reconfiguration behaviour, not
    incidental setup).
    """

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self._orig = {name: getattr(paths, name) for name in _PATH_ATTRS}

    def tearDown(self):
        # The final ``configure()`` left a live chat store behind; the
        # repeated-configure sequence is the subject, so no one owns
        # closing it — close it here before restoring the snapshot.
        if paths.chat_store is not None:
            paths.chat_store.close()
        for name, value in self._orig.items():
            setattr(paths, name, value)
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_instances_keep_separate_settings(self):
        # The module has always configured without the journal seam
        # (production WAL default); keep it that way.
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


class ChatStoreShutdownTemplateTest(PathsTemplateMixin, unittest.TestCase):
    """shutdown_all() must close the cached per-chat connections.

    ``configure()`` is incidental setup for the shutdown path; the
    board store comes from a template copy and the chat store still
    goes through the real configure() lifecycle. WAL default kept
    (this module has always configured without the journal seam).
    """

    template_journal_mode = None

    def setUp(self):
        super().setUp()
        self.tmpdir = tempfile.mkdtemp()
        self._orig = {name: getattr(paths, name) for name in _PATH_ATTRS}
        self._orig_shutdown_done = processes._shutdown_done
        processes._shutdown_done = False

    def tearDown(self):
        for name, value in self._orig.items():
            setattr(paths, name, value)
        # shutdown_all() closed the chat store; null the snapshot so a
        # later configure() cannot close an already-closed store.
        paths.chat_store = None
        processes._shutdown_done = self._orig_shutdown_done
        shutil.rmtree(self.tmpdir, ignore_errors=True)
        super().tearDown()

    def _make_store_with_open_connection(self):
        """Configure via the template, create a chat, cache its conn."""
        self.configure_paths(paths, root=self.tmpdir,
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


class ChatStoreShutdownTest(unittest.TestCase):
    """configure() must close the first store's cached connections.

    The reconfigure-closes-the-store behaviour *is* the subject, so
    configure() runs for real, un-templated.
    """

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self._orig = {name: getattr(paths, name) for name in _PATH_ATTRS}
        self._orig_shutdown_done = processes._shutdown_done
        processes._shutdown_done = False

    def tearDown(self):
        # The second ``configure()`` built a replacement store that
        # nothing else closes; close it before restoring the snapshot
        # so its flush-timer thread cannot outlive the test.
        if paths.chat_store is not None:
            paths.chat_store.close()
        for name, value in self._orig.items():
            setattr(paths, name, value)
        processes._shutdown_done = self._orig_shutdown_done
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _make_store_with_open_connection(self):
        """Configure a store, create a chat and cache its connection."""
        # No journal seam, matching the module's existing call.
        paths.configure(root=self.tmpdir,
                         data_dir=os.path.join(self.tmpdir, "data"))
        store = paths.chat_store
        chat = store.create_chat("shutdown test")
        store.add_message(chat["id"], "user", "hello")
        self.assertIn(chat["id"], store._chat_connections)
        return store, chat["id"]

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
        httpd = server.RalphManServer(("127.0.0.1", 0),
                                      server.RalphManHandler)
        thread = threading.Thread(target=httpd.serve_forever,
                                  daemon=True)
        thread.start()
        try:
            server.install_shutdown_handlers()
            # Real elapsed time is required here: this asserts a negative
            # (serve_forever is still alive after handler installation).
            # A virtual clock cannot compress real wall time for a
            # liveness proof, so the short real sleep stays.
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
