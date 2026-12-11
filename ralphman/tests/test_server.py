#!/usr/bin/env python3
"""Unit tests for the RalphMan server module (ralphman/server.py).

Focus: the multi-instance parameterization (configure(), CLI flags,
instance-suffixed pid/log/settings files, feeder launch arguments).

Run with:  python -m unittest ralphman.tests.test_server -v
"""

import atexit
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "migrations"))

import goals_api  # noqa: E402
import index_render  # noqa: E402
import paths  # noqa: E402
import processes  # noqa: E402
import server  # noqa: E402

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", ".."))
from tools.test_db import journal_mode_of  # noqa: E402

#: ``serve_forever`` poll interval for the test HTTP servers. Kept small so
#: ``shutdown()`` returns promptly; see ``test_board_api.py`` for details.
TEST_POLL_INTERVAL = 0.01

_PATH_ATTRS = ("ROOT_DIR", "GOALS_DIR", "RUNS_DIR", "FEEDER_SCRIPT",
               "FEEDER_LOG", "FEEDER_PID_FILE", "LOOP_PID_FILE",
               "INSTANCE",
               "DATA_DIR", "CHAT_DB_FILE", "chat_store",
               "settings_store")


class ConfigureTest(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self._orig = {name: getattr(paths, name) for name in _PATH_ATTRS}

    def tearDown(self):
        for name, value in self._orig.items():
            setattr(paths, name, value)
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_defaults_point_at_server_parent_directory(self):
        paths.configure()
        self.assertEqual(paths.ROOT_DIR, os.path.dirname(paths.APP_DIR))
        self.assertEqual(paths.GOALS_DIR,
                         os.path.join(paths.ROOT_DIR, "goals"))
        self.assertEqual(paths.RUNS_DIR,
                         os.path.join(paths.ROOT_DIR, ".ralph"))

    def test_root_sets_workspace_relative_paths(self):
        paths.configure(root=self.tmpdir,
                         data_dir=os.path.join(self.tmpdir, "data"))
        self.assertEqual(paths.ROOT_DIR, os.path.abspath(self.tmpdir))
        self.assertEqual(paths.GOALS_DIR,
                         os.path.join(self.tmpdir, "goals"))
        self.assertEqual(paths.RUNS_DIR,
                         os.path.join(self.tmpdir, ".ralph"))
        self.assertEqual(paths.FEEDER_SCRIPT,
                         os.path.join(self.tmpdir, "ralph_feeder.py"))

    def test_default_instance_keeps_unsuffixed_files(self):
        paths.configure(root=self.tmpdir,
                         data_dir=os.path.join(self.tmpdir, "data"))
        self.assertIsNone(paths.INSTANCE)
        self.assertEqual(paths.FEEDER_LOG,
                         os.path.join(paths.DATA_DIR, "feeder.log"))
        self.assertEqual(paths.FEEDER_PID_FILE,
                         os.path.join(paths.DATA_DIR, "feeder.pid"))
        self.assertEqual(paths.LOOP_PID_FILE,
                         os.path.join(paths.DATA_DIR, "loop.pid"))
        self.assertEqual(paths.settings_store.path,
                         os.path.join(paths.DATA_DIR, "settings.json"))

    def test_instance_suffixes_runtime_files(self):
        paths.configure(root=self.tmpdir, instance="beta",
                         data_dir=os.path.join(self.tmpdir, "data"))
        self.assertEqual(paths.INSTANCE, "beta")
        self.assertEqual(paths.FEEDER_LOG,
                         os.path.join(paths.DATA_DIR, "feeder-beta.log"))
        self.assertEqual(paths.FEEDER_PID_FILE,
                         os.path.join(paths.DATA_DIR, "feeder-beta.pid"))
        self.assertEqual(paths.LOOP_PID_FILE,
                         os.path.join(paths.DATA_DIR, "loop-beta.pid"))
        self.assertEqual(paths.settings_store.path,
                         os.path.join(paths.DATA_DIR, "settings-beta.json"))

    def test_instances_do_not_share_paths(self):
        paths.configure(root=self.tmpdir, instance="alpha",
                         data_dir=os.path.join(self.tmpdir, "data"))
        alpha = (paths.FEEDER_LOG, paths.FEEDER_PID_FILE,
                 paths.LOOP_PID_FILE, paths.settings_store.path)
        paths.configure(root=self.tmpdir, instance="beta",
                         data_dir=os.path.join(self.tmpdir, "data"))
        beta = (paths.FEEDER_LOG, paths.FEEDER_PID_FILE,
                paths.LOOP_PID_FILE, paths.settings_store.path)
        self.assertEqual(set(alpha) & set(beta), set())

    def test_configure_restores_defaults_without_arguments(self):
        paths.configure(root=self.tmpdir, instance="beta",
                         data_dir=os.path.join(self.tmpdir, "data"))
        paths.configure()
        self.assertEqual(paths.ROOT_DIR, os.path.dirname(paths.APP_DIR))
        self.assertEqual(paths.DATA_DIR, os.path.join(paths.APP_DIR, "data"))
        self.assertEqual(paths.FEEDER_LOG,
                         os.path.join(paths.DATA_DIR, "feeder.log"))
        self.assertEqual(paths.settings_store.path,
                         os.path.join(paths.DATA_DIR, "settings.json"))

    def test_data_dir_relocates_runtime_files(self):
        data_dir = os.path.join(self.tmpdir, "data")
        paths.configure(root=self.tmpdir, data_dir=data_dir)
        self.assertEqual(paths.DATA_DIR, data_dir)
        self.assertEqual(paths.FEEDER_LOG,
                         os.path.join(data_dir, "feeder.log"))
        self.assertEqual(paths.FEEDER_PID_FILE,
                         os.path.join(data_dir, "feeder.pid"))
        self.assertEqual(paths.LOOP_PID_FILE,
                         os.path.join(data_dir, "loop.pid"))
        self.assertEqual(paths.settings_store.path,
                         os.path.join(data_dir, "settings.json"))
        self.assertEqual(paths.CHAT_DB_FILE,
                         os.path.join(data_dir, "chats.db"))

    def test_data_dir_with_instance_suffixes_files(self):
        data_dir = os.path.join(self.tmpdir, "data")
        paths.configure(root=self.tmpdir, instance="beta", data_dir=data_dir)
        self.assertEqual(paths.FEEDER_LOG,
                         os.path.join(data_dir, "feeder-beta.log"))
        self.assertEqual(paths.settings_store.path,
                         os.path.join(data_dir, "settings-beta.json"))
        self.assertEqual(paths.CHAT_DB_FILE,
                         os.path.join(data_dir, "chats-beta.db"))

    def test_journal_mode_seam_defaults_to_wal(self):
        # Production default: no journal_mode argument at all. Both the
        # chat catalogue and the board database must stay WAL.
        paths.configure(root=self.tmpdir,
                         data_dir=os.path.join(self.tmpdir, "data"))
        for db_path in (paths.CHAT_DB_FILE, paths.BOARD_DB_FILE):
            mode = journal_mode_of(db_path)
            self.assertEqual(mode.lower(), "wal", db_path)

    def test_journal_mode_seam_off_is_forwarded_to_both_stores(self):
        # Test-only seam: an explicit journal mode replaces the WAL
        # pragma in both stores so throwaway databases skip the WAL
        # close-time checkpoint.
        paths.configure(root=self.tmpdir,
                         data_dir=os.path.join(self.tmpdir, "data"),
                         journal_mode="OFF")
        for db_path in (paths.CHAT_DB_FILE, paths.BOARD_DB_FILE):
            mode = journal_mode_of(db_path)
            self.assertNotEqual(mode.lower(), "wal", db_path)
            self.assertFalse(os.path.exists(db_path + "-wal"))
            self.assertFalse(os.path.exists(db_path + "-shm"))


class MainArgsTest(unittest.TestCase):
    """main() must accept --root/--instance and configure the server."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self._orig = {name: getattr(paths, name) for name in _PATH_ATTRS}
        self._orig_serve = server.ThreadingHTTPServer
        self._orig_ensure = goals_api.ensure_goals_dir
        self._orig_shutdown = processes.shutdown_all
        self._orig_sigterm = signal.getsignal(signal.SIGTERM)

    def tearDown(self):
        for name, value in self._orig.items():
            setattr(paths, name, value)
        server.ThreadingHTTPServer = self._orig_serve
        goals_api.ensure_goals_dir = self._orig_ensure
        processes.shutdown_all = self._orig_shutdown
        signal.signal(signal.SIGTERM, self._orig_sigterm)
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _run_main(self, argv):
        captured = {}

        class FakeServer:
            def __init__(self, address, handler):
                captured["address"] = address

            def serve_forever(self):
                raise KeyboardInterrupt

        server.ThreadingHTTPServer = FakeServer
        goals_api.ensure_goals_dir = lambda: None
        processes.shutdown_all = lambda: None
        old_argv = sys.argv
        sys.argv = ["server.py"] + argv
        try:
            server.main()
        finally:
            sys.argv = old_argv
        return captured

    def test_root_and_instance_flags_are_applied(self):
        self._run_main(["--root", self.tmpdir, "--instance", "beta",
                        "--data-dir", os.path.join(self.tmpdir, "data")])
        self.assertEqual(paths.ROOT_DIR, os.path.abspath(self.tmpdir))
        self.assertEqual(paths.INSTANCE, "beta")
        self.assertTrue(paths.LOOP_PID_FILE.endswith("loop-beta.pid"))

    def test_no_flags_keeps_defaults(self):
        self._run_main([])
        self.assertEqual(paths.ROOT_DIR, os.path.dirname(paths.APP_DIR))
        self.assertIsNone(paths.INSTANCE)
        self.assertEqual(paths.DATA_DIR, os.path.join(paths.APP_DIR, "data"))


class FeederStartArgsTest(unittest.TestCase):
    """feeder_start() must pass --workspace (and --instance) to the feeder."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self._orig = {name: getattr(paths, name) for name in _PATH_ATTRS}
        self._orig_popen = processes.subprocess.Popen
        self._orig_read_pid = processes._read_pid
        processes._feeder_process = None
        processes._read_pid = lambda: None

    def tearDown(self):
        for name, value in self._orig.items():
            setattr(paths, name, value)
        processes.subprocess.Popen = self._orig_popen
        processes._read_pid = self._orig_read_pid
        processes._feeder_process = None
        processes._write_pid = processes._write_pid  # no-op restore
        for path in (paths.FEEDER_PID_FILE, paths.LOOP_PID_FILE):
            try:
                os.remove(path)
            except OSError:
                pass
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _fake_popen(self, captured):
        class FakeProcess:
            pid = 31337

            def poll(self):
                return None

        def fake_popen(command, **kwargs):
            captured["command"] = command
            captured["cwd"] = kwargs.get("cwd")
            return FakeProcess()

        processes.subprocess.Popen = fake_popen

    def test_feeder_gets_workspace_flag(self):
        paths.configure(root=self.tmpdir,
                         data_dir=os.path.join(self.tmpdir, "data"))
        # Keep pid/log files inside the temp dir so the test never touches
        # the real ralphman/ runtime files.
        paths.FEEDER_PID_FILE = os.path.join(self.tmpdir, "feeder.pid")
        paths.LOOP_PID_FILE = os.path.join(self.tmpdir, "loop.pid")
        paths.FEEDER_LOG = os.path.join(self.tmpdir, "feeder.log")
        open(paths.FEEDER_SCRIPT, "w").close()
        captured = {}
        self._fake_popen(captured)
        ok, message = processes.feeder_start()
        self.assertTrue(ok, message)
        self.assertIn("--workspace", captured["command"])
        self.assertEqual(captured["command"][-1], os.path.abspath(self.tmpdir))
        self.assertEqual(captured["cwd"], os.path.abspath(self.tmpdir))
        self.assertNotIn("--instance", captured["command"])

    def test_feeder_gets_instance_flag_when_set(self):
        paths.configure(root=self.tmpdir, instance="beta",
                         data_dir=os.path.join(self.tmpdir, "data"))
        paths.FEEDER_PID_FILE = os.path.join(self.tmpdir, "feeder-beta.pid")
        paths.LOOP_PID_FILE = os.path.join(self.tmpdir, "loop-beta.pid")
        paths.FEEDER_LOG = os.path.join(self.tmpdir, "feeder-beta.log")
        open(paths.FEEDER_SCRIPT, "w").close()
        captured = {}
        self._fake_popen(captured)
        ok, message = processes.feeder_start()
        self.assertTrue(ok, message)
        self.assertIn("--instance", captured["command"])
        self.assertEqual(captured["command"][-1], "beta")

    def test_pid_files_are_instance_suffixed(self):
        paths.configure(root=self.tmpdir, instance="beta",
                         data_dir=os.path.join(self.tmpdir, "data"))
        paths.FEEDER_PID_FILE = os.path.join(self.tmpdir, "feeder-beta.pid")
        paths.LOOP_PID_FILE = os.path.join(self.tmpdir, "loop-beta.pid")
        paths.FEEDER_LOG = os.path.join(self.tmpdir, "feeder-beta.log")
        open(paths.FEEDER_SCRIPT, "w").close()
        self._fake_popen({})
        ok, message = processes.feeder_start()
        self.assertTrue(ok, message)
        self.assertTrue(os.path.isfile(paths.FEEDER_PID_FILE))
        self.assertTrue(os.path.isfile(paths.LOOP_PID_FILE))
        self.assertTrue(paths.FEEDER_PID_FILE.endswith("feeder-beta.pid"))
        self.assertTrue(paths.LOOP_PID_FILE.endswith("loop-beta.pid"))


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
        # Goal 06: shutdown_all() is idempotent — the signal path, the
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


class IndexRenderTest(unittest.TestCase):
    """_render_index() must assemble the page from skeleton + partials."""

    def test_render_assembles_partials_without_markers(self):
        data = index_render._render_index().decode("utf-8")
        self.assertNotIn("<!-- partial:", data)
        for needle in ('id="goal-list"', 'id="chat-thread"',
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
        cls.httpd = server.ThreadingHTTPServer(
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
        for needle in ('id="goal-list"', 'id="chat-thread"',
                       '<confirm-dialog'):
            self.assertIn(needle, body)

    def test_index_html_returns_assembled_page(self):
        with urllib.request.urlopen(self.base + "/index.html") as resp:
            self.assertEqual(resp.status, 200)
            body = resp.read().decode("utf-8")
        self.assertNotIn("<!-- partial:", body)
        self.assertIn('id="goal-list"', body)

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


class ReadRunTokensTest(unittest.TestCase):
    """goals_api.read_run exposes per-iteration token totals (goal 68).

    The totals are completion-only (goal T3): summed from the exported
    assistant events' usage through the shared token_usage helper, so
    they match the engine-recorded ``iterations.tokens`` for the same
    iteration. Runs recorded before usage existed report ``None`` so
    the Runs view can hide the tokens part.
    """

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self._orig_runs_dir = paths.RUNS_DIR
        paths.RUNS_DIR = os.path.join(self.tmpdir, ".ralph")
        os.makedirs(paths.RUNS_DIR)

    def tearDown(self):
        paths.RUNS_DIR = self._orig_runs_dir
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _make_run(self, run_id, events_by_iteration):
        run_dir = os.path.join(paths.RUNS_DIR, run_id)
        os.makedirs(run_dir)
        for iteration, events in events_by_iteration.items():
            path = os.path.join(run_dir, "iter-%02d.jsonl" % iteration)
            with open(path, "w", encoding="utf-8") as fh:
                for event in events:
                    fh.write(json.dumps(event) + "\n")
        return run_dir

    def test_sums_completion_tokens_per_iteration(self):
        self._make_run("20261207-181619-848154", {
            1: [
                {"event": "iteration_start", "iteration": 1},
                {"event": "assistant", "step": 1, "content": "a",
                 "usage": {"prompt_tokens": 100, "completion_tokens": 20,
                           "total_tokens": 120}},
                {"event": "assistant", "step": 2, "content": "b",
                 "usage": {"prompt_tokens": 50, "completion_tokens": 10,
                           "total_tokens": 60}},
            ],
            2: [
                {"event": "assistant", "step": 1, "content": "c",
                 "usage": {"prompt_tokens": 5, "completion_tokens": 5,
                           "total_tokens": 10}},
            ],
        })
        run = goals_api.read_run("20261207-181619-848154")
        self.assertEqual(run["iterations"], [1, 2])
        # Completion only: 20 + 10 = 30 and 5. The old prompt-inclusive
        # summing would have reported 180 and 10.
        self.assertEqual(run["iteration_tokens"], {"1": 30, "2": 5})

    def test_growing_prompt_is_not_summed(self):
        # Goal T3 regression: prompt tokens are the running context,
        # re-sent on every call. The old arithmetic summed
        # total_tokens (= prompt + completion) per call and inflated
        # the total by an order of magnitude; the recomputed total must
        # be the completion sum only.
        self._make_run("20261207-190000-000000", {
            1: [
                {"event": "assistant", "step": 1, "content": "a",
                 "usage": {"prompt_tokens": 1000, "completion_tokens": 30,
                           "total_tokens": 1030}},
                {"event": "assistant", "step": 2, "content": "b",
                 "usage": {"prompt_tokens": 2500, "completion_tokens": 40,
                           "total_tokens": 2540}},
                {"event": "assistant", "step": 3, "content": "c",
                 "usage": {"prompt_tokens": 4000, "completion_tokens": 50,
                           "total_tokens": 4050}},
            ],
        })
        run = goals_api.read_run("20261207-190000-000000")
        # 30 + 40 + 50 = 120. The old summing would have reported
        # 1030 + 2540 + 4050 = 7620.
        self.assertEqual(run["iteration_tokens"], {"1": 120})

    def test_malformed_usage_is_skipped(self):
        # A call whose usage is missing prompt_tokens is unusable and
        # contributes nothing (shared helper convention).
        self._make_run("20261207-200000-000000", {
            1: [
                {"event": "assistant", "step": 1, "content": "a",
                 "usage": {"completion_tokens": 99}},
                {"event": "assistant", "step": 2, "content": "b",
                 "usage": {"prompt_tokens": 100,
                           "completion_tokens": 20,
                           "total_tokens": 120}},
            ],
        })
        run = goals_api.read_run("20261207-200000-000000")
        self.assertEqual(run["iteration_tokens"], {"1": 20})

    def test_null_usage_reports_none(self):
        # Runs recorded before usage existed: usage is None (or absent).
        self._make_run("20261207-180000-000000", {
            1: [
                {"event": "assistant", "step": 1, "content": "a",
                 "usage": None},
                {"event": "assistant", "step": 2, "content": "b"},
            ],
        })
        run = goals_api.read_run("20261207-180000-000000")
        self.assertEqual(run["iteration_tokens"], {"1": None})


if __name__ == "__main__":
    unittest.main()
