#!/usr/bin/env python3
"""``main()`` tests for the control-plane entry point.

Covers the data-dir configuration, the data-dir lock, the handler
binding, and the shutdown behavior — driven with a fake server class
and a fake launch manager so nothing real is booted or spawned.
Split from ``test_control_plane.py`` (which covers the handler's
routes) by area: this module drives ``main()``; the other module
probes HTTP endpoints.

Run with:  python -m unittest ralphman.tests.control_plane_main_test -v
"""

from __future__ import annotations

import atexit
import logging
import os
import shutil
import signal
import sys
import tempfile
import threading
import unittest

sys_path_hack = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, sys_path_hack)
sys.path.insert(0, os.path.dirname(sys_path_hack))  # repo root, for shared/

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import ralphman.control_plane  # noqa: E402
control_plane = ralphman.control_plane  # noqa: F811
import ralphman.logging_setup  # noqa: E402
logging_setup = ralphman.logging_setup  # noqa: F811
import ralphman.paths  # noqa: E402
paths = ralphman.paths  # noqa: F811
from ralphman.server_support import server_handler  # noqa: E402
from paths_snapshot import restore_paths, snapshot_paths  # noqa: E402

class ControlPlaneMainTest(unittest.TestCase):
    """``main()``: data-dir configuration, the lock, and shutdown."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-cp-main-")
        self._saved = snapshot_paths()
        self._orig_serve = server_handler.RalphManServer
        self._orig_sigterm = signal.getsignal(signal.SIGTERM)
        # main() registers an atexit backstop per call; the registry it
        # appends to is private, so unregister the exact callback after
        # the test instead of trying to snapshot the list.
        self._atexit_backstops = []
        self._orig_atexit_register = atexit.register

        def _recording_register(func, *args):
            self._atexit_backstops.append((func, args))
            return self._orig_atexit_register(func, *args)

        atexit.register = _recording_register
        # main() calls setup_logging(), which would attach a
        # RotatingFileHandler to the root logger; snapshot the logging
        # state so nothing leaks into other tests.
        self._orig_handlers = list(logging.getLogger().handlers)
        self._orig_level = logging.getLogger().level
        self._orig_configured = logging_setup._configured
        self._orig_excepthook = threading.excepthook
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
        threading.excepthook = self._orig_excepthook
        atexit.register = self._orig_atexit_register
        for func, _args in self._atexit_backstops:
            try:
                atexit.unregister(func)
            except ValueError:
                pass  # never registered (the recorder replaced register)
        if paths.chat_store is not None:
            paths.chat_store.close()
        restore_paths(self._saved)
        server_handler.RalphManServer = self._orig_serve
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _run_main(self, argv):
        captured = {}
        self._captured = captured

        class FakeServer:
            def __init__(self, address, handler):
                captured["address"] = address
                captured["handler"] = handler

            def serve_forever(self):
                raise KeyboardInterrupt

        server_handler.RalphManServer = FakeServer
        old_argv = sys.argv
        sys.argv = ["control_plane.py"] + argv
        try:
            return control_plane.main()
        finally:
            sys.argv = old_argv
            # main() registered an atexit backstop for this run; drop it
            # so it cannot fire against this test's (now removed) state.
            for func, _args in self._atexit_backstops:
                try:
                    atexit.unregister(func)
                except ValueError:
                    pass
            self._atexit_backstops.clear()

    def test_main_configures_data_dir_binds_and_releases(self):
        data_dir = os.path.join(self.tmpdir, "cp-data")
        # The launched-instance shutdown path: the manager's shutdown()
        # is recorded, never allowed to spawn or stop a real process.
        stopped = []

        class RecordingManager:
            def shutdown(self, entries):
                stopped.extend(entries)

        self._saved_manager = paths.launch_manager
        paths.launch_manager = RecordingManager()
        try:
            result = self._run_main(["--data-dir", data_dir])
        finally:
            paths.launch_manager = self._saved_manager
        self.assertEqual(result, 0)
        captured = self._captured
        self.assertEqual(captured["address"], ("127.0.0.1", 8100))
        self.assertIs(captured["handler"], control_plane.ControlPlaneHandler)
        # The data dir was configured and locked: the registry's
        # resolution target is the control plane's own data dir.
        self.assertEqual(paths.DATA_DIR, os.path.abspath(data_dir))
        self.assertTrue(os.path.isdir(data_dir))
        # The lock is released after main() returns (a second control
        # plane can take the same data dir immediately).
        import ralphman.data_dir_lock as data_dir_lock
        lock = data_dir_lock.acquire_data_dir_lock()
        try:
            self.assertIsNotNone(lock)
        finally:
            data_dir_lock.release_data_dir_lock(lock)

    def test_main_refuses_a_second_control_plane_on_the_same_data_dir(self):
        data_dir = os.path.join(self.tmpdir, "cp-data")
        import ralphman.data_dir_lock as data_dir_lock
        lock = data_dir_lock.acquire_data_dir_lock(data_dir)
        try:
            result = self._run_main(["--data-dir", data_dir])
        finally:
            data_dir_lock.release_data_dir_lock(lock)
        self.assertEqual(result, 1)


if __name__ == "__main__":
    unittest.main()
