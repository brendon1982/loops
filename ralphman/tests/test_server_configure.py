#!/usr/bin/env python3
"""Unit tests for the multi-instance parameterization of the RalphMan
server module (ralphman/server.py): ``paths.configure()``, the CLI
flags accepted by ``main()``, and the feeder launch arguments.

Split out of the former ``test_server.py``. The shared harness lives in
``server_helpers.py``.

Run with:  python -m unittest ralphman.tests.test_server_configure -v
"""

import logging
import os
import shutil
import signal
import sys
import tempfile
import threading
import unittest
from unittest import mock

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from server_helpers import (  # noqa: F401
    _PATH_ATTRS,
    goals_api,
    logging_setup,
    paths,
    processes,
    server,
    journal_mode_of,
)
import scheduler_service  # noqa: E402


class _Noop:
    """Stand-in for a scheduler-service component: every call is a no-op.

    ``server.main()`` recovers/starts the scheduler, coordinator,
    exporter and every consumer through ``scheduler_service`` getters.
    Tests that run ``main()`` against sandbox paths swap these getters
    for no-ops so no real component (and no production database) is
    touched.
    """

    def __getattr__(self, name):
        return lambda *args, **kwargs: None


class ConfigureTest(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self._orig = {name: getattr(paths, name) for name in _PATH_ATTRS}

    def tearDown(self):
        for name, value in self._orig.items():
            setattr(paths, name, value)
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_defaults_point_at_server_parent_directory(self):
        # Sandbox the "defaults": APP_DIR is monkeypatched to a temp dir
        # so the bare configure() resolves the default paths (and builds
        # its stores) inside the sandbox instead of the real
        # ralphman/data/. The assertions are unchanged.
        sandbox_app = os.path.join(self.tmpdir, "app")
        os.makedirs(sandbox_app, exist_ok=True)
        paths.APP_DIR = sandbox_app
        paths.configure()
        self.assertEqual(paths.ROOT_DIR, os.path.dirname(sandbox_app))
        self.assertEqual(paths.GOALS_DIR,
                         os.path.join(paths.ROOT_DIR, "goals"))
        self.assertEqual(paths.RUNS_DIR,
                         os.path.join(paths.ROOT_DIR, ".ralph"))
        # The real data directory must never be touched.
        self.assertTrue(paths.DATA_DIR.startswith(self.tmpdir))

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
        # Sandbox the "defaults" via APP_DIR (see
        # test_defaults_point_at_server_parent_directory).
        sandbox_app = os.path.join(self.tmpdir, "app")
        os.makedirs(sandbox_app, exist_ok=True)
        paths.APP_DIR = sandbox_app
        paths.configure(root=self.tmpdir, instance="beta",
                         data_dir=os.path.join(self.tmpdir, "data"))
        paths.configure()
        self.assertEqual(paths.ROOT_DIR, os.path.dirname(sandbox_app))
        self.assertEqual(paths.DATA_DIR, os.path.join(sandbox_app, "data"))
        self.assertEqual(paths.FEEDER_LOG,
                         os.path.join(paths.DATA_DIR, "feeder.log"))
        self.assertEqual(paths.settings_store.path,
                         os.path.join(paths.DATA_DIR, "settings.json"))
        self.assertTrue(paths.DATA_DIR.startswith(self.tmpdir))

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
        # server.main() calls setup_logging(), which would
        # attach a RotatingFileHandler to the root logger pointing at
        # the *production* data/server.log. Snapshot the logging state
        # so nothing leaks into other tests (or the production log).
        self._orig_handlers = list(logging.getLogger().handlers)
        self._orig_level = logging.getLogger().level
        self._orig_configured = logging_setup._configured
        self._orig_excepthook = threading.excepthook
        logging_setup.reset_logging()

    def tearDown(self):
        # Close handlers installed by setup_logging first so the log
        # file is released, then restore the pre-test logging state.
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
        threading.excepthook = self._orig_excepthook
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
        # main([]) runs a bare paths.configure(), which would resolve
        # the defaults (and build the stores) against the real
        # ralphman/data/. Sandbox every production touchpoint:
        # * APP_DIR -> temp dir, so the "defaults" resolve inside the
        #   sandbox (setup_logging then writes server.log there too);
        # * the scheduler_service getters -> no-ops, so no real
        #   scheduler/coordinator/consumer is recovered or started;
        # * the pid readers -> None, so shutdown_all() in main()'s
        #   finally block cannot taskkill a live production pid.
        sandbox_app = os.path.join(self.tmpdir, "app")
        os.makedirs(sandbox_app, exist_ok=True)
        noop = _Noop()
        with unittest.mock.patch.object(paths, "APP_DIR", sandbox_app), \
                unittest.mock.patch.object(
                    processes, "_read_pid", lambda: None), \
                unittest.mock.patch.object(
                    processes, "_read_loop_pid", lambda: None), \
                unittest.mock.patch.object(
                    scheduler_service, "get_scheduler", lambda: noop), \
                unittest.mock.patch.object(
                    scheduler_service, "get_coordinator", lambda: noop), \
                unittest.mock.patch.object(
                    scheduler_service, "get_log_exporter", lambda: noop), \
                unittest.mock.patch.object(
                    scheduler_service, "get_pipeline_consumer",
                    lambda: noop), \
                unittest.mock.patch.object(
                    scheduler_service, "get_watch_dispatcher",
                    lambda: noop), \
                unittest.mock.patch.object(
                    scheduler_service, "get_chat_consumer", lambda: noop), \
                unittest.mock.patch.object(
                    scheduler_service, "get_health_aggregator",
                    lambda: noop), \
                unittest.mock.patch.object(
                    scheduler_service, "start_watchdog", lambda: None), \
                unittest.mock.patch.object(
                    scheduler_service, "run_watchdog_pass",
                    lambda: None), \
                unittest.mock.patch.object(
                    scheduler_service, "run_stuck_chat_sweep",
                    lambda: None):
            self._run_main([])
        self.assertEqual(paths.ROOT_DIR, os.path.dirname(sandbox_app))
        self.assertIsNone(paths.INSTANCE)
        self.assertEqual(paths.DATA_DIR, os.path.join(sandbox_app, "data"))
        # The real data directory must never be touched.
        self.assertTrue(paths.DATA_DIR.startswith(self.tmpdir))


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


if __name__ == "__main__":
    unittest.main()
