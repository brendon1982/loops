#!/usr/bin/env python3
"""Tests for the control-plane entry point (``ralphman/control_plane.py``).

The control plane is a thin separate process: it serves the registry
API, the aggregated instance status, and the switcher shell — and
nothing else. These tests cover, through the real ``ControlPlaneHandler``
on a real loopback HTTP server:

* the registry CRUD + drift + supervision endpoints work;
* the registry database and the launcher logs land in the control
  plane's own data dir (never a workspace's data location);
* board/chat/scheduler/settings/events/health endpoints are 404 —
  the control plane never serves them;
* ``/`` and ``/index.html`` serve the assembled control-plane shell;
* the CORS routes are the back-channel only — the identity GET
  (``GET /api/workspaces/<id>``) and the peers pair (``<id>/peers``,
  ``<id>/events``, covered in ``test_control_plane_backchannel.py``)
  answer ``Access-Control-Allow-Origin: *`` while every other
  control-plane route stays header-free;
* a plain workspace server answers no registry path on any verb — and
  leaks no CORS header anywhere.

The ``main()`` entry-point behavior is covered separately in
``control_plane_main_test.py``.

No real server is ever booted as an instance: the launch manager is
injected through ``paths.launch_manager`` built on a fake spawner and a
scripted liveness probe (the ``test_registry_launch_api`` pattern), and
``main()`` is driven with a fake server class.

Run with:  python -m unittest ralphman.tests.server.test_control_plane -v
"""

from __future__ import annotations

import json
import os
import shutil
import signal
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
import ralphman.registry.backchannel as backchannel  # noqa: E402
import ralphman.registry.launch as launch  # noqa: E402
from ralphman.server_support import server_handler  # noqa: E402
from ralphman.registry.launch import LaunchManager  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from db_template import PathsTemplateMixin  # noqa: E402
from paths_snapshot import (  # noqa: E402
    restore_paths,
    snapshot_paths,
)
from server_helpers import TEST_POLL_INTERVAL  # noqa: E402


def _request(url, method="GET", body=None):
    """Perform an HTTP request; returns (status, headers, body_bytes)."""
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, resp.headers, resp.read()
    except urllib.error.HTTPError as exc:
        # Read AND close the error response: an unclosed HTTPError keeps
        # its socket open (ResourceWarning) and, with a body pending,
        # can make Windows reset the connection on close.
        with exc:
            return exc.code, exc.headers, exc.read()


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


class ControlPlaneHandlerTest(PathsTemplateMixin, unittest.TestCase):
    """HTTP-level tests for the control plane's registry-only surface."""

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

    def setUp(self):
        super().setUp()  # per-test board template copy (harness)
        self._saved = snapshot_paths()
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-control-plane-")
        self.data_dir = os.path.join(self.tmpdir, "cp-data")
        # The control plane never serves chat or board, so the harness
        # board template is not moved into place (the control plane's
        # data dir must stay free of database files). The harness's own
        # journal-mode seam feeds a bare configure() with the lazy
        # store seam, so no chat catalogue is ever migrated either.
        paths.configure(root=self.tmpdir, data_dir=self.data_dir,
                        journal_mode=self.template_journal_mode,
                        lazy_stores=True)
        # configure() resets the lazily built slots; the routes must
        # re-resolve against the fresh paths, not a stale store or
        # manager from a previous test.
        paths.registry_store = None
        paths.launch_manager = None
        # A fresh shutdown flag per test: the module-level Event is
        # process-wide, and a set flag from a previous test (or the
        # main() path) would make every peers stream exit at once.
        self._saved_shutdown = backchannel.peers_shutdown
        backchannel.peers_shutdown = threading.Event()
        # Script the liveness probe and install the fake-spawner
        # manager. ``launch.py`` binds ``pid_is_alive`` into its own
        # module globals at import, so the double must be installed on
        # the ``launch`` module object.
        self._alive_pids = set()
        self._saved_probe = launch.pid_is_alive
        launch.pid_is_alive = self._pid_is_alive
        self.spawner = _RecordingSpawner()
        self.manager = LaunchManager(spawner=self.spawner,
                                     sleeper=self._fake_sleep)
        paths.launch_manager = self.manager

    def tearDown(self):
        launch.pid_is_alive = self._saved_probe
        backchannel.peers_shutdown = self._saved_shutdown
        paths.registry_store = None
        paths.launch_manager = None
        if paths.chat_store is not None:
            paths.chat_store.close()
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

    def _json(self, path, method="GET", body=None):
        status, _headers, raw = _request(self.base + path, method, body)
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except ValueError:
            parsed = raw
        return status, parsed

    def _create(self, **overrides):
        """POST one registry entry with sensible defaults; returns body."""
        body = {
            "name": "alpha",
            "workspace_directory": os.path.join(self.tmpdir, "alpha"),
            "data_dir": os.path.join(self.tmpdir, "alpha-data"),
            "port": 8123,
        }
        body.update(overrides)
        os.makedirs(body["workspace_directory"], exist_ok=True)
        status, result = self._json("/api/workspaces", "POST", body)
        self.assertEqual(status, 201, result)
        return result

    def _instance_url(self, entry_id, sub):
        """Registry instance sub-path (fed to ``_json``, which adds the base)."""
        return "/api/workspaces/%s/%s" % (entry_id, sub)

    # -- registry surface works ------------------------------------------------

    def test_registry_crud_works(self):
        entry = self._create()
        self.assertEqual(entry["name"], "alpha")
        status, listed = self._json("/api/workspaces")
        self.assertEqual(status, 200)
        self.assertEqual([e["id"] for e in listed["workspaces"]],
                         [entry["id"]])
        status, updated = self._json(
            "/api/workspaces/" + entry["id"], "PUT", {"port": 9001})
        self.assertEqual(status, 200, updated)
        self.assertEqual(updated["port"], 9001)
        status, _ = self._json("/api/workspaces/" + entry["id"], "DELETE")
        self.assertEqual(status, 200)
        status, _ = self._json("/api/workspaces/" + entry["id"])
        self.assertEqual(status, 404)

    def test_registry_db_lands_in_the_control_plane_data_dir(self):
        # The registry database resolves through paths.DATA_DIR at
        # request time: with the control plane's own --data-dir
        # configured, the file must be created there — and the
        # workspace data location (the entry's data_dir) must stay
        # untouched.
        entry = self._create()
        registry_db = os.path.join(self.data_dir, "registry.db")
        self.assertTrue(os.path.isfile(registry_db), registry_db)
        self._json("/api/workspaces/" + entry["id"])  # a read request
        self.assertFalse(
            os.path.exists(os.path.join(self.tmpdir, "alpha-data",
                                        "registry.db")))

    def test_instance_supervision_launches_via_derived_command(self):
        entry = self._create()
        # exit_on_terminate: the fake exits on the graceful request, so
        # the stop returns immediately instead of burning the grace period.
        proc = _FakeProc(pid=4242, alive=True, exit_on_terminate=True)
        self.spawner.proc = proc
        self._alive_pids.add(4242)
        status, body = self._json(
            self._instance_url(entry["id"], "start"), "POST", {})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["status"], "running")
        self.assertTrue(body["managed"])
        self.assertEqual(body["pid"], 4242)
        # The spawn used the derived command with the registry values.
        self.assertEqual(len(self.spawner.argvs), 1)
        joined = " ".join(self.spawner.argvs[0])
        self.assertIn("--root", joined)
        self.assertIn("--data-dir", joined)
        # The derived command must not bake in --instance: the workspace
        # owns one data location with unsuffixed file names.
        self.assertNotIn("--instance", joined)
        self.assertIn("--port 8123", joined)
        # The launcher log lands in the control plane's data dir.
        launch_log = os.path.join(self.data_dir, "alpha-launch.log")
        self.assertTrue(os.path.isfile(launch_log), launch_log)
        # Stop it again through the API.
        status, body = self._json(
            self._instance_url(entry["id"], "stop"), "POST", {})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["status"], "stopped")

    def test_aggregated_status_endpoint(self):
        entry = self._create()
        beta = self._create(name="beta", port=8124,
                            workspace_directory=os.path.join(
                                self.tmpdir, "beta"),
                            data_dir=os.path.join(self.tmpdir, "beta-data"))
        proc = _FakeProc(pid=4343, alive=True)
        self.spawner.proc = proc
        self._alive_pids.add(4343)
        self._json(self._instance_url(entry["id"], "start"), "POST", {})
        status, body = self._json("/api/workspaces-status")
        self.assertEqual(status, 200, body)
        # Every registry entry is reported, started or not.
        by_id = {s["workspace_id"]: s for s in body["statuses"]}
        self.assertEqual(set(by_id), {entry["id"], beta["id"]})
        self.assertEqual(by_id[entry["id"]]["status"], "running")
        self.assertEqual(by_id[beta["id"]]["status"], "stopped")
        self.assertFalse(by_id[beta["id"]]["managed"])

    # -- everything else is 404 -------------------------------------------------

    def test_board_chat_and_other_endpoints_are_not_served(self):
        for path in ("/api/board", "/api/board/history", "/api/board/cards",
                     "/api/chats", "/api/runs", "/api/settings",
                     "/api/events", "/api/health", "/api/status",
                     "/api/scheduler/status"):
            status, _ = self._json(path)
            self.assertEqual(status, 404, path)
        for method, path in (("POST", "/api/board/cards"),
                             ("POST", "/api/chats"),
                             ("POST", "/api/scheduler/start"),
                             ("PUT", "/api/board/features/x"),
                             ("DELETE", "/api/scheduler/stop"),
                             ("DELETE", "/api/chats/x")):
            status, _ = self._json(path, method,
                                   {} if method != "DELETE" else None)
            self.assertEqual(status, 404, "%s %s" % (method, path))

    def test_404_with_request_body_is_served_cleanly(self):
        # A POST/PUT with a body on an unrouted path must not RST the
        # connection (WinError 10053): the handler drains the body
        # before answering 404, so the client always gets a full
        # response instead of an aborted read.
        for method in ("POST", "PUT"):
            status, parsed = self._json("/api/not-a-route",
                                        method, {"payload": "x" * 256})
            self.assertEqual(status, 404, method)
            self.assertEqual(parsed, {"error": "Not found"})

    def test_no_board_or_chat_database_is_ever_created(self):
        # Exercise the registry surface, then prove the control plane
        # never opened a board or chat database in its data dir.
        entry = self._create()
        self._json(self._instance_url(entry["id"], "status"))
        self._json("/api/workspaces-status")
        for name in ("chats.db", "board.db", "settings.json"):
            self.assertFalse(
                os.path.exists(os.path.join(self.data_dir, name)), name)

    def test_index_serves_the_control_plane_shell(self):
        for path in ("/", "/index.html"):
            status, _headers, raw = _request(self.base + path)
            self.assertEqual(status, 200, path)
            html = raw.decode("utf-8")
            # The shell carries the switcher view and its bootstrap,
            # and none of the workspace server's other views.
            self.assertIn('id="workspaces-view"', html)
            self.assertIn("js/control_main.js", html)
            self.assertNotIn("view-board.html", html)
            self.assertNotIn("js/board.js", html)
            self.assertNotIn("js/chat.js", html)
            # UI scoping contract: no workspace-server view modules or
            # identity affordances load on the control plane's page.
            for name in ("js/events-view.js", "js/health-view.js",
                         "js/runs.js", "js/settings.js"):
                self.assertNotIn(name, html)
            self.assertNotIn("js/instance-indicator.js", html)

    # -- CORS on the identity back-channel only --------------------------------

    def test_identity_get_is_cross_origin_readable(self):
        entry = self._create()
        status, headers, raw = _request(
            self.base + "/api/workspaces/" + entry["id"])
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(raw.decode("utf-8"))["name"], "alpha")
        self.assertEqual(headers.get("Access-Control-Allow-Origin"), "*")

    def test_cors_header_is_absent_everywhere_else(self):
        entry = self._create()
        probes = [
            ("GET", "/api/workspaces", None),
            ("GET", "/api/workspaces/drift", None),
            ("GET", "/api/workspaces/%s/status" % entry["id"], None),
            ("GET", "/api/workspaces/%s/drift" % entry["id"], None),
            ("GET", "/api/workspaces-status", None),
            ("GET", "/", None),
            ("GET", "/js/workspaces.js", None),
        ]
        writes = [
            ("POST", "/api/workspaces", {"name": "beta"}),
            ("POST", "/api/workspaces/%s/stop" % entry["id"], None),
            ("PUT", "/api/workspaces/%s" % entry["id"], {"name": "gamma"}),
            ("DELETE", "/api/workspaces/%s" % entry["id"], None),
        ]
        for method, path, body in probes + writes:
            with self.subTest(method=method, path=path):
                _status, headers, _raw = _request(
                    self.base + path, method, body)
                self.assertNotIn("Access-Control-Allow-Origin", headers,
                                 "%s %s" % (method, path))

    def test_static_assets_are_served(self):
        status, _headers, raw = _request(self.base + "/js/workspaces.js")
        self.assertEqual(status, 200)
        self.assertIn(b"createWorkspacesModule", raw)


class WorkspaceServerRetiresRegistryRoutesTest(PathsTemplateMixin,
                                               unittest.TestCase):
    """A workspace server answers ``/api/workspaces*`` with 404.

    The registry and supervision routes belong to the control plane;
    the workspace server's handler routes no registry paths at all, so
    every method falls through to its generic 404. These tests boot a
    plain ``server_support.server_handler.RalphManHandler`` (no store, no launch
    manager — the routes must 404 before any resolution could happen)
    and probe each registry verb.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()  # class-level board template (harness)
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0),
                                        server_handler.RalphManHandler)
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

    def test_registry_paths_are_404_on_every_verb(self):
        fake_id = "0123456789abcdef0123456789abcdef"
        probes = [
            ("GET", "/api/workspaces"),
            ("GET", "/api/workspaces/" + fake_id),
            ("GET", "/api/workspaces/" + fake_id + "/status"),
            ("GET", "/api/workspaces/" + fake_id + "/drift"),
            ("GET", "/api/workspaces/drift"),
            ("GET", "/api/workspaces-status"),
            ("POST", "/api/workspaces"),
            ("POST", "/api/workspaces/" + fake_id + "/start"),
            ("POST", "/api/workspaces/" + fake_id + "/stop"),
            ("PUT", "/api/workspaces/" + fake_id),
            ("DELETE", "/api/workspaces/" + fake_id),
        ]
        for method, path in probes:
            with self.subTest(method=method, path=path):
                body = {} if method in ("POST", "PUT") else None
                status, headers, _raw = _request(
                    self.base + path, method, body)
                self.assertEqual(status, 404,
                                 "%s %s" % (method, path))
                # No CORS header may leak out of the workspace server:
                # the identity back-channel is control-plane-only.
                self.assertNotIn("Access-Control-Allow-Origin", headers,
                                 "%s %s" % (method, path))


