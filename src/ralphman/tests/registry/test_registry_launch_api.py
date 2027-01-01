#!/usr/bin/env python3
"""HTTP-level tests for the instance-supervision API (fake spawner only).

Covers ``/api/workspaces/<id>/start|stop|status`` and the delete-refusal
gate through the control plane's real handler
(``ControlPlaneHandler`` — instance supervision is control-plane-only):
starting an instance, reading
its status, stopping it, refusing a delete while the instance runs, and
allowing the delete once it is stopped. No real server is ever booted —
the launch manager is injected through ``paths.launch_manager`` built on
a fake spawner and a scripted liveness probe, and the registry store is
resolved through ``paths`` at request time like production.

The handler resolves the launch manager through ``paths.launch_manager``
(``get_launch_manager`` honours a direct assignment), so each test's
injected manager is what the routes use. ``paths.DATA_DIR`` is sandboxed
to the per-test temp dir so launcher logs never land in the real data
directory.

Run with:  python -m unittest ralphman.tests.registry.test_registry_launch_api -v
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

sys_path_hack = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..")
sys.path.insert(0, sys_path_hack)
sys.path.insert(0, os.path.dirname(sys_path_hack))  # repo root, for shared/

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import ralphman.control_plane  # noqa: E402
control_plane = ralphman.control_plane  # noqa: F811
import ralphman.paths  # noqa: E402
paths = ralphman.paths  # noqa: F811
import ralphman.registry.launch as launch  # noqa: E402
from ralphman.registry.launch import LaunchManager  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from db_template import PathsTemplateMixin  # noqa: E402
from paths_snapshot import (  # noqa: E402
    restore_paths,
    snapshot_paths,
)
from server_helpers import TEST_POLL_INTERVAL  # noqa: E402


def _request(url, method="GET", body=None):
    """Perform an HTTP request; returns (status, parsed_json_body)."""
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


class _FakeProc:
    """Scripted stand-in for ``subprocess.Popen`` (fake spawner's product).

    ``alive`` drives the scripted liveness probe; ``terminate``/``kill``
    flip it. ``wait`` raises ``TimeoutExpired`` while alive and returns
    instantly once exited, mirroring the Popen protocol the manager's
    graceful-stop loop relies on.
    """

    def __init__(self, pid=4242, alive=True, exit_on_terminate=False):
        self.pid = pid
        self.alive = alive
        self.exit_on_terminate = exit_on_terminate

    def terminate(self):
        if self.exit_on_terminate:
            self.alive = False

    def kill(self):
        self.alive = False

    def poll(self):
        return None if self.alive else 0

    def wait(self, timeout=None):
        if self.alive:
            raise subprocess.TimeoutExpired(cmd="fake", timeout=timeout)
        return 0


class _RecordingSpawner:
    """Fake spawner: records argv, returns the scripted fake process."""

    def __init__(self):
        self.argvs = []
        self.proc = None

    def __call__(self, argv):
        self.argvs.append(list(argv))
        return self.proc


class RegistryLaunchApiTest(PathsTemplateMixin, unittest.TestCase):
    """HTTP-level tests for the instance-supervision routes."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()  # class-level board template (harness)
        # One HTTP server for the whole class: the handler resolves the
        # launch manager and registry store through ``paths`` at request
        # time, so each test's injected manager and fresh paths config
        # are honoured by the shared server.
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0),
                                        control_plane.ControlPlaneHandler)
        cls.base = "http://127.0.0.1:%d" % cls.httpd.server_address[1]
        cls.thread = threading.Thread(
            target=cls.httpd.serve_forever,
            kwargs={"poll_interval": TEST_POLL_INTERVAL},
            daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(timeout=5)
        super().tearDownClass()  # remove the class template dir

    def setUp(self):
        super().setUp()  # per-test board template copy (harness)
        self._saved = snapshot_paths()
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-launch-api-")
        self.configure_paths(paths, root=self.tmpdir,
                             data_dir=os.path.join(self.tmpdir, "data"))
        # configure() resets the lazily built slots; the routes must
        # re-resolve against the fresh paths, not a stale store or
        # manager from a previous test.
        paths.registry_store = None
        paths.launch_manager = None
        # Script the liveness probe and install the fake-spawner
        # manager. ``launch.py`` binds ``pid_is_alive`` into its own
        # module globals at import, so the double must be installed on
        # the ``launch`` module object (patching the connhealth source
        # modules alone would not reach the manager's calls).
        self._alive_pids = set()
        self._saved_probe = launch.pid_is_alive
        launch.pid_is_alive = self._pid_is_alive
        self.spawner = _RecordingSpawner()
        self.manager = LaunchManager(
            spawner=self.spawner, sleeper=self._fake_sleep)
        paths.launch_manager = self.manager

    def tearDown(self):
        launch.pid_is_alive = self._saved_probe
        paths.registry_store = None
        paths.launch_manager = None
        restore_paths(self._saved)
        shutil.rmtree(self.tmpdir, ignore_errors=True)
        super().tearDown()  # remove the per-test board template copy

    def _fake_sleep(self, seconds):
        """Bound the real grace-loop wait instead of spinning."""
        import time
        time.sleep(min(seconds, 0.005))

    def _pid_is_alive(self, pid):
        """Scripted liveness: a pid is alive while present in the set."""
        return pid in self._alive_pids

    # -- helpers -------------------------------------------------------------

    def _create(self, **overrides):
        """POST one registry entry with sensible defaults; returns body."""
        body = {
            "name": "alpha",
            "workspace_directory": os.path.join(self.tmpdir, "alpha"),
            "data_dir": os.path.join(self.tmpdir, "alpha-data"),
            "port": 8123,
        }
        body.update(overrides)
        status, result = _request(self.base + "/api/workspaces", "POST",
                                  body)
        self.assertEqual(status, 201, result)
        return result

    def _instance_url(self, entry_id, sub):
        return "%s/api/workspaces/%s/%s" % (self.base, entry_id, sub)

    # -- start / status --------------------------------------------------------

    def test_start_reports_running_and_builds_command(self):
        entry = self._create()
        proc = _FakeProc(pid=4242, alive=True)
        self.spawner.proc = proc
        self._alive_pids.add(4242)
        status, body = _request(self._instance_url(entry["id"], "start"),
                                "POST")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["status"], "running")
        self.assertTrue(body["managed"])
        self.assertEqual(body["pid"], 4242)
        self.assertEqual(body["port"], 8123)
        # The spawn used the built command with the registry values.
        self.assertEqual(len(self.spawner.argvs), 1)
        argv = self.spawner.argvs[0]
        joined = " ".join(argv)
        self.assertIn("--root", joined)
        self.assertIn("--data-dir", joined)
        # The derived command must not bake in --instance: the workspace
        # owns one data location with unsuffixed file names.
        self.assertNotIn("--instance", joined)
        self.assertIn("--port 8123", joined)

    def test_start_uses_the_declared_launch_command_when_set(self):
        entry = self._create(
            launch_command="python C:/dist/ralphman/server.py "
                           "--root C:/declared --port 9999")
        proc = _FakeProc(pid=4242, alive=True)
        self.spawner.proc = proc
        self._alive_pids.add(4242)
        status, body = _request(self._instance_url(entry["id"], "start"),
                                "POST")
        self.assertEqual(status, 200, body)
        self.assertEqual(len(self.spawner.argvs), 1)
        # The declared template wins verbatim (shlex-split); the derived
        # flags are not appended on top of it.
        self.assertEqual(self.spawner.argvs[0], [
            "python", "C:/dist/ralphman/server.py",
            "--root", "C:/declared", "--port", "9999",
        ])

    def test_start_refuses_double_launch_while_running(self):
        entry = self._create()
        self.spawner.proc = _FakeProc(pid=4242, alive=True)
        self._alive_pids.add(4242)
        status, _ = _request(self._instance_url(entry["id"], "start"),
                             "POST")
        self.assertEqual(status, 200)
        # Second start while the instance runs: the manager refuses.
        status, body = _request(self._instance_url(entry["id"], "start"),
                                "POST")
        self.assertEqual(status, 409, body)
        self.assertEqual(len(self.spawner.argvs), 1)

    def test_status_running_then_stopped_after_external_death(self):
        entry = self._create()
        self.spawner.proc = _FakeProc(pid=4242, alive=True)
        self._alive_pids.add(4242)
        _request(self._instance_url(entry["id"], "start"), "POST")
        status, body = _request(self._instance_url(entry["id"], "status"))
        self.assertEqual(status, 200, body)
        self.assertEqual(body["status"], "running")
        # Simulate an external kill: the pid is no longer alive.
        self._alive_pids.discard(4242)
        status, body = _request(self._instance_url(entry["id"], "status"))
        self.assertEqual(status, 200, body)
        self.assertEqual(body["status"], "stopped")
        self.assertFalse(body["managed"])

    def test_status_stopped_when_never_started(self):
        entry = self._create()
        status, body = _request(self._instance_url(entry["id"], "status"))
        self.assertEqual(status, 200, body)
        self.assertEqual(body["status"], "stopped")
        self.assertFalse(body["managed"])
        self.assertEqual(self.spawner.argvs, [])

    def test_start_unknown_id_returns_404(self):
        status, _ = _request(
            self._instance_url("0123456789abcdef0123456789abcdef", "start"),
            "POST")
        self.assertEqual(status, 404)

    # -- stop ------------------------------------------------------------------

    def test_stop_terminates_gracefully(self):
        entry = self._create()
        proc = _FakeProc(pid=4242, alive=True, exit_on_terminate=True)
        self.spawner.proc = proc
        self._alive_pids.add(4242)
        _request(self._instance_url(entry["id"], "start"), "POST")
        status, body = _request(self._instance_url(entry["id"], "stop"),
                                "POST")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["status"], "stopped")
        self.assertFalse(proc.alive)

    def test_stop_of_not_running_instance_is_noop(self):
        entry = self._create()
        status, body = _request(self._instance_url(entry["id"], "stop"),
                                "POST")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["status"], "stopped")
        self.assertEqual(self.spawner.argvs, [])

    # -- delete refusal --------------------------------------------------------

    def test_delete_refused_while_instance_running(self):
        entry = self._create()
        self.spawner.proc = _FakeProc(pid=4242, alive=True)
        self._alive_pids.add(4242)
        _request(self._instance_url(entry["id"], "start"), "POST")
        status, body = _request(
            self.base + "/api/workspaces/" + entry["id"], "DELETE")
        self.assertEqual(status, 409, body)
        self.assertIn("error", body)
        # The entry still exists after the refused delete.
        status, fetched = _request(
            self.base + "/api/workspaces/" + entry["id"])
        self.assertEqual(status, 200)
        self.assertEqual(fetched["id"], entry["id"])

    def test_delete_succeeds_after_instance_stopped(self):
        entry = self._create()
        proc = _FakeProc(pid=4242, alive=True, exit_on_terminate=True)
        self.spawner.proc = proc
        self._alive_pids.add(4242)
        _request(self._instance_url(entry["id"], "start"), "POST")
        _request(self._instance_url(entry["id"], "stop"), "POST")
        status, body = _request(
            self.base + "/api/workspaces/" + entry["id"], "DELETE")
        self.assertEqual(status, 200, body)
        self.assertEqual(body, {"ok": True})
        status, _ = _request(self.base + "/api/workspaces/" + entry["id"])
        self.assertEqual(status, 404)

    def test_delete_succeeds_when_never_started(self):
        entry = self._create()
        status, body = _request(
            self.base + "/api/workspaces/" + entry["id"], "DELETE")
        self.assertEqual(status, 200, body)
        self.assertEqual(body, {"ok": True})


if __name__ == "__main__":
    unittest.main()
