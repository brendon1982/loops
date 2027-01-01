#!/usr/bin/env python3
"""Unit tests for the multi-instance parameterization of the RalphMan
server module (ralphman/server.py): ``paths.configure()``, the CLI
flags accepted by ``main()``.

Split out of the former ``test_server.py``. The shared harness lives in
``server_helpers.py``.

Run with:  python -m unittest ralphman.tests.server.test_server_configure -v
"""

# Template-harness classification (see db_template.py):
# Every test in this module is left un-templated because
# ``paths.configure()`` is the subject under test, not incidental
# setup. The scenarios here assert on configure() semantics directly:
# production defaults, instance-suffix derivation, store rebuilding on
# reconfigure, thread shutdown, journal-mode forwarding, and the
# sandboxed APP_DIR fix. Running configure() through the
# ``PathsTemplateMixin`` would replace exactly the behaviour these
# tests verify, so converting any of them would weaken or gut the
# coverage. Do not template this module.

import logging
import os
import shutil
import signal
import sys
import tempfile
import threading
import unittest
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
from server_helpers import (  # noqa: F401
    _PATH_ATTRS,
    goals_api,
    logging_setup,
    paths,
    processes,
    server,
    journal_mode_of,
)
import ralphman.scheduler_service as scheduler_service  # noqa: E402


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


class _RecordingService(_Noop):
    """A no-op component that records its ``start()`` call."""

    def __init__(self, started):
        self._started = started

    def start(self):
        self._started.append(self)

    def __getattr__(self, name):
        return lambda *args, **kwargs: None


class ConfigureTest(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self._orig = {name: getattr(paths, name) for name in _PATH_ATTRS}

    def tearDown(self):
        # ``configure()`` closes the store it inherited from the
        # previous configuration and builds a fresh one against the
        # sandboxed data dir; the test never uses it, so close it now
        # (before the temp dir goes away) instead of leaking its
        # flush-timer thread.
        if paths.chat_store is not None:
            paths.chat_store.close()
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
        # The export tree follows the data dir (decision 10), not the
        # source root: the user never sees run artifacts in the checkout.
        self.assertEqual(paths.RUNS_DIR,
                         os.path.join(paths.DATA_DIR, ".ralph"))
        # The real data directory must never be touched.
        self.assertTrue(paths.DATA_DIR.startswith(self.tmpdir))

    def test_root_does_not_move_runs_dir(self):
        # ``--root`` relocates the workspace (source) root; RUNS_DIR is
        # data-derived and must not follow it (decision 10).
        data_dir = os.path.join(self.tmpdir, "data")
        paths.configure(root=self.tmpdir, data_dir=data_dir)
        self.assertEqual(paths.ROOT_DIR, os.path.abspath(self.tmpdir))
        self.assertEqual(paths.RUNS_DIR, os.path.join(data_dir, ".ralph"))

    def test_runs_dir_is_recomputed_and_materialized_by_configure(self):
        # Every configure() call repoints RUNS_DIR at the current data
        # dir and creates the tree, so the Logs view has a root to list
        # even before the exporter's first pass.
        first = os.path.join(self.tmpdir, "data-a")
        second = os.path.join(self.tmpdir, "data-b")
        paths.configure(data_dir=first)
        self.assertEqual(paths.RUNS_DIR, os.path.join(first, ".ralph"))
        self.assertTrue(os.path.isdir(paths.RUNS_DIR))
        paths.configure(data_dir=second)
        self.assertEqual(paths.RUNS_DIR, os.path.join(second, ".ralph"))
        self.assertTrue(os.path.isdir(paths.RUNS_DIR))

    def test_default_instance_keeps_unsuffixed_files(self):
        paths.configure(root=self.tmpdir,
                         data_dir=os.path.join(self.tmpdir, "data"))
        self.assertIsNone(paths.INSTANCE)
        self.assertEqual(paths.settings_store.path,
                         os.path.join(paths.DATA_DIR, "settings.json"))
        self.assertEqual(paths.BOARD_DB_FILE,
                         os.path.join(paths.DATA_DIR, "board.db"))

    def test_goal_db_path_ignores_instance_suffix(self):
        # Goal databases are deliberately NOT instanced: card IDs are
        # globally unique, so per-card goal files cannot collide across
        # instances sharing a data dir.
        # Import the board package through the ralphman package so its
        # ``_common`` consults the same ``paths`` copy this test configures.
        try:
            from ralphman import board as board_module
        except ImportError:  # running with ralphman/ itself on sys.path
            import ralphman.board as board_module
        data_dir = os.path.join(self.tmpdir, "data")
        paths.configure(root=self.tmpdir, instance="beta", data_dir=data_dir)
        # ``goal_db_path`` resolves DATA_DIR at call time through the
        # already-imported paths twin, so the configuration above
        # (bare twin, configured by every other test in this class)
        # is what it consults.
        goal_path = board_module.goal_db_path("abc123")
        self.assertEqual(os.path.basename(goal_path), "goal-abc123.db")
        self.assertNotIn("beta", os.path.basename(goal_path))
        self.assertEqual(os.path.dirname(goal_path),
                         os.path.join(data_dir, "goals"))

    def test_instance_suffixes_runtime_files(self):
        paths.configure(root=self.tmpdir, instance="beta",
                         data_dir=os.path.join(self.tmpdir, "data"))
        self.assertEqual(paths.INSTANCE, "beta")
        self.assertEqual(paths.settings_store.path,
                         os.path.join(paths.DATA_DIR, "settings-beta.json"))
        self.assertEqual(paths.BOARD_DB_FILE,
                         os.path.join(paths.DATA_DIR, "board-beta.db"))

    def test_instances_do_not_share_paths(self):
        paths.configure(root=self.tmpdir, instance="alpha",
                         data_dir=os.path.join(self.tmpdir, "data"))
        alpha = (paths.settings_store.path,)
        paths.configure(root=self.tmpdir, instance="beta",
                         data_dir=os.path.join(self.tmpdir, "data"))
        beta = (paths.settings_store.path,)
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
        self.assertEqual(paths.settings_store.path,
                         os.path.join(paths.DATA_DIR, "settings.json"))
        self.assertTrue(paths.DATA_DIR.startswith(self.tmpdir))

    def test_data_dir_relocates_runtime_files(self):
        data_dir = os.path.join(self.tmpdir, "data")
        paths.configure(root=self.tmpdir, data_dir=data_dir)
        self.assertEqual(paths.DATA_DIR, data_dir)
        self.assertEqual(paths.settings_store.path,
                         os.path.join(data_dir, "settings.json"))
        self.assertEqual(paths.CHAT_DB_FILE,
                         os.path.join(data_dir, "chats.db"))

    def test_data_dir_with_instance_suffixes_files(self):
        data_dir = os.path.join(self.tmpdir, "data")
        paths.configure(root=self.tmpdir, instance="beta", data_dir=data_dir)
        self.assertEqual(paths.settings_store.path,
                         os.path.join(data_dir, "settings-beta.json"))
        self.assertEqual(paths.CHAT_DB_FILE,
                         os.path.join(data_dir, "chats-beta.db"))
        self.assertEqual(paths.BOARD_DB_FILE,
                         os.path.join(data_dir, "board-beta.db"))

    def test_journal_mode_seam_defaults_to_wal(self):
        # Production default: no journal_mode argument at all. Both the
        # chat catalogue and the board database must stay WAL. The
        # board store is built lazily, so resolve it through
        # ``get_board_store()`` (the accessor every consumer uses) to
        # observe its database.
        paths.configure(root=self.tmpdir,
                         data_dir=os.path.join(self.tmpdir, "data"))
        mode = journal_mode_of(paths.CHAT_DB_FILE)
        self.assertEqual(mode.lower(), "wal", paths.CHAT_DB_FILE)
        store = paths.get_board_store()
        self.assertEqual(store.journal_mode, None)
        mode = journal_mode_of(paths.BOARD_DB_FILE)
        self.assertEqual(mode.lower(), "wal", paths.BOARD_DB_FILE)

    def test_journal_mode_seam_off_is_forwarded_to_both_stores(self):
        # Test-only seam: an explicit journal mode replaces the WAL
        # pragma in both stores so throwaway databases skip the WAL
        # close-time checkpoint. The seam is remembered by configure()
        # and forwarded to the lazily built board store.
        paths.configure(root=self.tmpdir,
                         data_dir=os.path.join(self.tmpdir, "data"),
                         journal_mode="OFF")
        for db_path in (paths.CHAT_DB_FILE, paths.BOARD_DB_FILE):
            mode = journal_mode_of(db_path)
            self.assertNotEqual(mode.lower(), "wal", db_path)
            self.assertFalse(os.path.exists(db_path + "-wal"))
            self.assertFalse(os.path.exists(db_path + "-shm"))
        store = paths.get_board_store()
        self.assertEqual(store.journal_mode, "OFF")
        self.assertNotEqual(journal_mode_of(paths.BOARD_DB_FILE).lower(), "wal")


class MainArgsTest(unittest.TestCase):
    """main() must accept --root/--instance and configure the server."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self._orig = {name: getattr(paths, name) for name in _PATH_ATTRS}
        self._orig_serve = server.RalphManServer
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
        # ``main()`` configures the server, which closes the inherited
        # store and builds a fresh sandbox one; close it now so its
        # flush-timer thread cannot outlive the test.
        if paths.chat_store is not None:
            paths.chat_store.close()
        for name, value in self._orig.items():
            setattr(paths, name, value)
        server.RalphManServer = self._orig_serve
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

        server.RalphManServer = FakeServer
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

    def test_no_flags_keeps_defaults(self):
        # main([]) runs a bare paths.configure(), which would resolve
        # the defaults (and build the stores) against the real
        # ralphman/data/. Sandbox every production touchpoint:
        # * APP_DIR -> temp dir, so the "defaults" resolve inside the
        #   sandbox (setup_logging then writes server.log there too);
        # * the scheduler_service getters -> no-ops, so no real
        #   scheduler/coordinator/consumer is recovered or started;
        # * shutdown_all() -> no-op, so main()'s finally block cannot
        #   touch live production workers.
        sandbox_app = os.path.join(self.tmpdir, "app")
        os.makedirs(sandbox_app, exist_ok=True)
        noop = _Noop()
        worker_started = []
        with unittest.mock.patch.object(paths, "APP_DIR", sandbox_app), \
                unittest.mock.patch.object(
                    scheduler_service, "get_subagent_worker",
                    lambda: _RecordingService(worker_started)), \
                unittest.mock.patch.object(
                    scheduler_service, "get_scheduler", lambda: noop), \
                unittest.mock.patch.object(
                    scheduler_service, "get_coordinator", lambda: noop), \
                unittest.mock.patch.object(
                    scheduler_service, "get_log_exporter", lambda: noop), \
                unittest.mock.patch.object(
                    scheduler_service, "get_watch_dispatcher",
                    lambda: noop), \
                unittest.mock.patch.object(
                    scheduler_service, "get_chat_consumer", lambda: noop), \
                unittest.mock.patch.object(
                    scheduler_service, "get_card_link_consumer",
                    lambda: noop), \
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
        # The subagent worker starts at BOOT, independent of "Start
        # work": a queued brief is durable work whose parked-batch
        # delivery must fire (and whose health heartbeat must publish)
        # even when the system was never started.
        self.assertEqual(len(worker_started), 1)
        # The real data directory must never be touched.
        self.assertTrue(paths.DATA_DIR.startswith(self.tmpdir))


if __name__ == "__main__":
    unittest.main()
