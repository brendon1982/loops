#!/usr/bin/env python3
"""Unit tests for the RalphMan server module (ralphman/server.py).

Focus: the multi-instance parameterization (configure(), CLI flags,
instance-suffixed pid/log/settings files, feeder launch arguments).

Run with:  python -m unittest ralphman.tests.test_server -v
"""

import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import server  # noqa: E402

_PATH_ATTRS = ("ROOT_DIR", "GOALS_DIR", "RUNS_DIR", "FEEDER_SCRIPT",
               "FEEDER_LOG", "FEEDER_PID_FILE", "LOOP_PID_FILE",
               "GOAL_FILE", "PROGRESS_FILE", "SETTINGS_FILE", "INSTANCE",
               "DATA_DIR", "CHAT_DB_FILE", "chat_store")


class ConfigureTest(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self._orig = {name: getattr(server, name) for name in _PATH_ATTRS}

    def tearDown(self):
        for name, value in self._orig.items():
            setattr(server, name, value)
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_defaults_point_at_server_parent_directory(self):
        server.configure()
        self.assertEqual(server.ROOT_DIR, os.path.dirname(server.APP_DIR))
        self.assertEqual(server.GOALS_DIR,
                         os.path.join(server.ROOT_DIR, "goals"))
        self.assertEqual(server.RUNS_DIR,
                         os.path.join(server.ROOT_DIR, ".ralph"))
        self.assertEqual(server.GOAL_FILE,
                         os.path.join(server.ROOT_DIR, "GOAL.md"))
        self.assertEqual(server.PROGRESS_FILE,
                         os.path.join(server.ROOT_DIR, "PROGRESS.md"))

    def test_root_sets_workspace_relative_paths(self):
        server.configure(root=self.tmpdir,
                         data_dir=os.path.join(self.tmpdir, "data"))
        self.assertEqual(server.ROOT_DIR, os.path.abspath(self.tmpdir))
        self.assertEqual(server.GOALS_DIR,
                         os.path.join(self.tmpdir, "goals"))
        self.assertEqual(server.RUNS_DIR,
                         os.path.join(self.tmpdir, ".ralph"))
        self.assertEqual(server.FEEDER_SCRIPT,
                         os.path.join(self.tmpdir, "ralph_feeder.py"))
        self.assertEqual(server.GOAL_FILE,
                         os.path.join(self.tmpdir, "GOAL.md"))
        self.assertEqual(server.PROGRESS_FILE,
                         os.path.join(self.tmpdir, "PROGRESS.md"))

    def test_default_instance_keeps_unsuffixed_files(self):
        server.configure(root=self.tmpdir,
                         data_dir=os.path.join(self.tmpdir, "data"))
        self.assertIsNone(server.INSTANCE)
        self.assertEqual(server.FEEDER_LOG,
                         os.path.join(server.DATA_DIR, "feeder.log"))
        self.assertEqual(server.FEEDER_PID_FILE,
                         os.path.join(server.DATA_DIR, "feeder.pid"))
        self.assertEqual(server.LOOP_PID_FILE,
                         os.path.join(server.DATA_DIR, "loop.pid"))
        self.assertEqual(server.SETTINGS_FILE,
                         os.path.join(server.DATA_DIR, "settings.json"))

    def test_instance_suffixes_runtime_files(self):
        server.configure(root=self.tmpdir, instance="beta",
                         data_dir=os.path.join(self.tmpdir, "data"))
        self.assertEqual(server.INSTANCE, "beta")
        self.assertEqual(server.FEEDER_LOG,
                         os.path.join(server.DATA_DIR, "feeder-beta.log"))
        self.assertEqual(server.FEEDER_PID_FILE,
                         os.path.join(server.DATA_DIR, "feeder-beta.pid"))
        self.assertEqual(server.LOOP_PID_FILE,
                         os.path.join(server.DATA_DIR, "loop-beta.pid"))
        self.assertEqual(server.SETTINGS_FILE,
                         os.path.join(server.DATA_DIR, "settings-beta.json"))

    def test_instances_do_not_share_paths(self):
        server.configure(root=self.tmpdir, instance="alpha",
                         data_dir=os.path.join(self.tmpdir, "data"))
        alpha = (server.FEEDER_LOG, server.FEEDER_PID_FILE,
                 server.LOOP_PID_FILE, server.SETTINGS_FILE)
        server.configure(root=self.tmpdir, instance="beta",
                         data_dir=os.path.join(self.tmpdir, "data"))
        beta = (server.FEEDER_LOG, server.FEEDER_PID_FILE,
                server.LOOP_PID_FILE, server.SETTINGS_FILE)
        self.assertEqual(set(alpha) & set(beta), set())

    def test_configure_restores_defaults_without_arguments(self):
        server.configure(root=self.tmpdir, instance="beta",
                         data_dir=os.path.join(self.tmpdir, "data"))
        server.configure()
        self.assertEqual(server.ROOT_DIR, os.path.dirname(server.APP_DIR))
        self.assertEqual(server.DATA_DIR, os.path.join(server.APP_DIR, "data"))
        self.assertEqual(server.FEEDER_LOG,
                         os.path.join(server.DATA_DIR, "feeder.log"))
        self.assertEqual(server.SETTINGS_FILE,
                         os.path.join(server.DATA_DIR, "settings.json"))

    def test_data_dir_relocates_runtime_files(self):
        data_dir = os.path.join(self.tmpdir, "data")
        server.configure(root=self.tmpdir, data_dir=data_dir)
        self.assertEqual(server.DATA_DIR, data_dir)
        self.assertEqual(server.FEEDER_LOG,
                         os.path.join(data_dir, "feeder.log"))
        self.assertEqual(server.FEEDER_PID_FILE,
                         os.path.join(data_dir, "feeder.pid"))
        self.assertEqual(server.LOOP_PID_FILE,
                         os.path.join(data_dir, "loop.pid"))
        self.assertEqual(server.SETTINGS_FILE,
                         os.path.join(data_dir, "settings.json"))
        self.assertEqual(server.CHAT_DB_FILE,
                         os.path.join(data_dir, "chats.db"))

    def test_data_dir_with_instance_suffixes_files(self):
        data_dir = os.path.join(self.tmpdir, "data")
        server.configure(root=self.tmpdir, instance="beta", data_dir=data_dir)
        self.assertEqual(server.FEEDER_LOG,
                         os.path.join(data_dir, "feeder-beta.log"))
        self.assertEqual(server.SETTINGS_FILE,
                         os.path.join(data_dir, "settings-beta.json"))
        self.assertEqual(server.CHAT_DB_FILE,
                         os.path.join(data_dir, "chats-beta.db"))


class MainArgsTest(unittest.TestCase):
    """main() must accept --root/--instance and configure the server."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self._orig = {name: getattr(server, name) for name in _PATH_ATTRS}
        self._orig_serve = server.ThreadingHTTPServer
        self._orig_ensure = server.ensure_goals_dir
        self._orig_shutdown = server.shutdown_all

    def tearDown(self):
        for name, value in self._orig.items():
            setattr(server, name, value)
        server.ThreadingHTTPServer = self._orig_serve
        server.ensure_goals_dir = self._orig_ensure
        server.shutdown_all = self._orig_shutdown
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _run_main(self, argv):
        captured = {}

        class FakeServer:
            def __init__(self, address, handler):
                captured["address"] = address

            def serve_forever(self):
                raise KeyboardInterrupt

        server.ThreadingHTTPServer = FakeServer
        server.ensure_goals_dir = lambda: None
        server.shutdown_all = lambda: None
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
        self.assertEqual(server.ROOT_DIR, os.path.abspath(self.tmpdir))
        self.assertEqual(server.INSTANCE, "beta")
        self.assertTrue(server.LOOP_PID_FILE.endswith("loop-beta.pid"))

    def test_no_flags_keeps_defaults(self):
        self._run_main([])
        self.assertEqual(server.ROOT_DIR, os.path.dirname(server.APP_DIR))
        self.assertIsNone(server.INSTANCE)
        self.assertEqual(server.DATA_DIR, os.path.join(server.APP_DIR, "data"))


class FeederStartArgsTest(unittest.TestCase):
    """feeder_start() must pass --workspace (and --instance) to the feeder."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self._orig = {name: getattr(server, name) for name in _PATH_ATTRS}
        self._orig_popen = server.subprocess.Popen
        self._orig_read_pid = server._read_pid
        server._feeder_process = None
        server._read_pid = lambda: None

    def tearDown(self):
        for name, value in self._orig.items():
            setattr(server, name, value)
        server.subprocess.Popen = self._orig_popen
        server._read_pid = self._orig_read_pid
        server._feeder_process = None
        server._write_pid = server._write_pid  # no-op restore
        for path in (server.FEEDER_PID_FILE, server.LOOP_PID_FILE):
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

        server.subprocess.Popen = fake_popen

    def test_feeder_gets_workspace_flag(self):
        server.configure(root=self.tmpdir,
                         data_dir=os.path.join(self.tmpdir, "data"))
        # Keep pid/log files inside the temp dir so the test never touches
        # the real ralphman/ runtime files.
        server.FEEDER_PID_FILE = os.path.join(self.tmpdir, "feeder.pid")
        server.LOOP_PID_FILE = os.path.join(self.tmpdir, "loop.pid")
        server.FEEDER_LOG = os.path.join(self.tmpdir, "feeder.log")
        open(server.FEEDER_SCRIPT, "w").close()
        captured = {}
        self._fake_popen(captured)
        ok, message = server.feeder_start()
        self.assertTrue(ok, message)
        self.assertIn("--workspace", captured["command"])
        self.assertEqual(captured["command"][-1], os.path.abspath(self.tmpdir))
        self.assertEqual(captured["cwd"], os.path.abspath(self.tmpdir))
        self.assertNotIn("--instance", captured["command"])

    def test_feeder_gets_instance_flag_when_set(self):
        server.configure(root=self.tmpdir, instance="beta",
                         data_dir=os.path.join(self.tmpdir, "data"))
        server.FEEDER_PID_FILE = os.path.join(self.tmpdir, "feeder-beta.pid")
        server.LOOP_PID_FILE = os.path.join(self.tmpdir, "loop-beta.pid")
        server.FEEDER_LOG = os.path.join(self.tmpdir, "feeder-beta.log")
        open(server.FEEDER_SCRIPT, "w").close()
        captured = {}
        self._fake_popen(captured)
        ok, message = server.feeder_start()
        self.assertTrue(ok, message)
        self.assertIn("--instance", captured["command"])
        self.assertEqual(captured["command"][-1], "beta")

    def test_pid_files_are_instance_suffixed(self):
        server.configure(root=self.tmpdir, instance="beta",
                         data_dir=os.path.join(self.tmpdir, "data"))
        server.FEEDER_PID_FILE = os.path.join(self.tmpdir, "feeder-beta.pid")
        server.LOOP_PID_FILE = os.path.join(self.tmpdir, "loop-beta.pid")
        server.FEEDER_LOG = os.path.join(self.tmpdir, "feeder-beta.log")
        open(server.FEEDER_SCRIPT, "w").close()
        self._fake_popen({})
        ok, message = server.feeder_start()
        self.assertTrue(ok, message)
        self.assertTrue(os.path.isfile(server.FEEDER_PID_FILE))
        self.assertTrue(os.path.isfile(server.LOOP_PID_FILE))
        self.assertTrue(server.FEEDER_PID_FILE.endswith("feeder-beta.pid"))
        self.assertTrue(server.LOOP_PID_FILE.endswith("loop-beta.pid"))


class SettingsEndpointTest(unittest.TestCase):
    """get_settings()/save_settings() must use the instance settings file."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self._orig = {name: getattr(server, name) for name in _PATH_ATTRS}

    def tearDown(self):
        for name, value in self._orig.items():
            setattr(server, name, value)
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_save_then_get_uses_instance_file(self):
        data_dir = os.path.join(self.tmpdir, "data")
        path = os.path.join(data_dir, "settings-beta.json")
        server.configure(root=self.tmpdir, instance="beta", data_dir=data_dir)
        saved = server.save_settings({"maxSteps": 11})
        self.assertEqual(saved["maxSteps"], 11)
        self.assertTrue(os.path.isfile(path))
        self.assertEqual(server.get_settings()["maxSteps"], 11)

    def test_instances_keep_separate_settings(self):
        data_dir = os.path.join(self.tmpdir, "data")
        alpha_path = os.path.join(data_dir, "settings-alpha.json")
        beta_path = os.path.join(data_dir, "settings-beta.json")
        server.configure(root=self.tmpdir, instance="alpha", data_dir=data_dir)
        server.save_settings({"maxSteps": 3})
        server.configure(root=self.tmpdir, instance="beta", data_dir=data_dir)
        self.assertEqual(server.get_settings()["maxSteps"], 250)  # default
        server.save_settings({"maxSteps": 4})
        self.assertEqual(server.get_settings()["maxSteps"], 4)
        server.configure(root=self.tmpdir, instance="alpha", data_dir=data_dir)
        self.assertEqual(server.get_settings()["maxSteps"], 3)
        self.assertTrue(os.path.isfile(alpha_path))
        self.assertTrue(os.path.isfile(beta_path))


class ChatStoreShutdownTest(unittest.TestCase):
    """shutdown_all() and configure() must close cached SQLite connections."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self._orig = {name: getattr(server, name) for name in _PATH_ATTRS}
        self._orig_read_pid = server._read_pid
        self._orig_read_loop_pid = server._read_loop_pid
        server._feeder_process = None
        server._read_pid = lambda: None
        server._read_loop_pid = lambda: None

    def tearDown(self):
        for name, value in self._orig.items():
            setattr(server, name, value)
        server._read_pid = self._orig_read_pid
        server._read_loop_pid = self._orig_read_loop_pid
        server._feeder_process = None
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _make_store_with_open_connection(self):
        """Configure a store, create a chat and cache its connection."""
        server.configure(root=self.tmpdir,
                         data_dir=os.path.join(self.tmpdir, "data"))
        store = server.chat_store
        chat = store.create_chat("shutdown test")
        store.add_message(chat["id"], "user", "hello")
        self.assertIn(chat["id"], store._chat_connections)
        return store, chat["id"]

    def test_shutdown_all_closes_cached_connections(self):
        store, chat_id = self._make_store_with_open_connection()
        conn = store._chat_connections[chat_id]
        server.shutdown_all()
        self.assertEqual(store._chat_connections, {})
        with self.assertRaises(Exception):
            conn.execute("SELECT 1")

    def test_configure_twice_closes_first_store_connections(self):
        first_store, chat_id = self._make_store_with_open_connection()
        first_conn = first_store._chat_connections[chat_id]
        server.configure(root=self.tmpdir,
                         data_dir=os.path.join(self.tmpdir, "data"))
        self.assertIsNot(server.chat_store, first_store)
        self.assertEqual(first_store._chat_connections, {})
        with self.assertRaises(Exception):
            first_conn.execute("SELECT 1")


class IndexRenderTest(unittest.TestCase):
    """_render_index() must assemble the page from skeleton + partials."""

    def test_render_assembles_partials_without_markers(self):
        data = server._render_index().decode("utf-8")
        self.assertNotIn("<!-- partial:", data)
        for needle in ('id="goal-list"', 'id="chat-thread"',
                       'id="confirm-overlay"', 'id="run-list"'):
            self.assertIn(needle, data)
        self.assertTrue(data.startswith("<!DOCTYPE html>"))
        self.assertTrue(data.rstrip().endswith("</html>"))

    def test_missing_partial_raises(self):
        template_path = os.path.join(server.STATIC_DIR, "index.html")
        with open(template_path, "r", encoding="utf-8") as fh:
            template = fh.read()
        try:
            with open(template_path, "w", encoding="utf-8") as fh:
                fh.write(template + "\n<!-- partial: does-not-exist.html -->\n")
            with self.assertRaises(OSError):
                server._render_index()
        finally:
            with open(template_path, "w", encoding="utf-8") as fh:
                fh.write(template)

    def test_traversal_in_partial_name_raises(self):
        template_path = os.path.join(server.STATIC_DIR, "index.html")
        with open(template_path, "r", encoding="utf-8") as fh:
            template = fh.read()
        try:
            with open(template_path, "w", encoding="utf-8") as fh:
                fh.write(template + "\n<!-- partial: ../server.py -->\n")
            with self.assertRaises(ValueError):
                server._render_index()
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
        cls.thread = threading.Thread(target=cls.httpd.serve_forever,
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
                       'id="confirm-overlay"'):
            self.assertIn(needle, body)

    def test_index_html_returns_assembled_page(self):
        with urllib.request.urlopen(self.base + "/index.html") as resp:
            self.assertEqual(resp.status, 200)
            body = resp.read().decode("utf-8")
        self.assertNotIn("<!-- partial:", body)
        self.assertIn('id="goal-list"', body)

    def test_missing_partial_yields_500(self):
        template_path = os.path.join(server.STATIC_DIR, "index.html")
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
        template_path = os.path.join(server.STATIC_DIR, "index.html")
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


if __name__ == "__main__":
    unittest.main()
