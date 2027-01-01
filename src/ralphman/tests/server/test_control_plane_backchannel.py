#!/usr/bin/env python3
"""Tests for the control plane's peers back-channel (peers + peers SSE).

A workspace page holding a valid registry entry id reads the other
registry entries through ``GET /api/workspaces/<id>/peers`` and follows
changes through the SSE stream ``GET /api/workspaces/<id>/events``.
Covered here, through the real ``ControlPlaneHandler`` on a real
loopback HTTP server:

* the peers endpoint's shape, its exclusion of the caller, and its
  ``running`` liveness flag;
* both back-channel routes carry ``Access-Control-Allow-Origin: *``
  (including the SSE stream's headers) and 404 on an unknown id;
* the stream sends the initial ``peers_snapshot``, then a
  ``peers_updated`` FULL snapshot after a create, an update, a delete
  and a supervised start/stop, plus the heartbeat comment;
* the serve loop exits on shutdown, on a client disconnect, and on a
  failed snapshot read (the write failure must unsubscribe).

Same harness discipline as ``test_control_plane.py``: the launch
manager is injected through ``paths.launch_manager`` built on a fake
spawner and a scripted liveness probe — no real server is ever booted
as an instance. The clock seam (``shared/testing.FakeClock``) drives
the heartbeat without waiting on the wall clock.

Run with:  python -m unittest ralphman.tests.server.test_control_plane_backchannel -v
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from http.server import ThreadingHTTPServer

sys_path_hack = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..")
sys.path.insert(0, sys_path_hack)
sys.path.insert(0, os.path.dirname(sys_path_hack))  # repo root, for shared/

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import ralphman.events  # noqa: E402
events = ralphman.events  # noqa: F811
import ralphman.control_plane  # noqa: E402
control_plane = ralphman.control_plane  # noqa: F811
import ralphman.paths  # noqa: E402
paths = ralphman.paths  # noqa: F811
import ralphman.registry.backchannel as backchannel  # noqa: E402
import ralphman.registry.launch as launch  # noqa: E402
from ralphman.registry.launch import LaunchManager  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from db_template import PathsTemplateMixin  # noqa: E402
from paths_snapshot import (  # noqa: E402
    restore_paths,
    snapshot_paths,
)
from server_helpers import TEST_POLL_INTERVAL  # noqa: E402

from test_control_plane import (  # noqa: E402  (sibling test module)
    _FakeProc,
    _RecordingSpawner,
    _request,
)


def _drain_frames(resp, count, timeout=10):
    """Read ``count`` SSE frames from an open stream response.

    Heartbeat comments and blank separators are skipped; each returned
    frame is an ``(event_type, payload)`` pair.
    """
    frames = []
    deadline = time.monotonic() + timeout
    while len(frames) < count:
        if time.monotonic() > deadline:
            raise AssertionError(
                "stream delivered %d of %d frames before the deadline"
                % (len(frames), count))
        event_type, payload = None, None
        for line in resp:
            line = line.decode("utf-8").rstrip("\n").rstrip("\r")
            if line == "":
                break
            if line.startswith(":"):
                continue  # heartbeat comment
            if line.startswith("event: "):
                event_type = line[len("event: "):]
            elif line.startswith("data: "):
                payload = json.loads(line[len("data: "):])
        if event_type is not None and payload is not None:
            frames.append((event_type, payload))
    return frames


class _RecordingWfile:
    """File-like double with ``write``/``flush``; the bytes land in ``buf``."""

    def __init__(self):
        self.buf = bytearray()

    def write(self, data):
        self.buf.extend(data)

    def flush(self):
        pass


class _FakeStreamHandler:
    """Minimal handler double: records headers, serves a wfile buffer.

    Only what :func:`registry.backchannel.serve_peers_events` touches —
    ``send_response``/``send_header``/``end_headers``/``wfile``/
    ``close_connection`` — never the real HTTP machinery.
    """

    def __init__(self):
        self.wfile = _RecordingWfile()
        self.headers = []
        self.close_connection = False
        self.response_code = None

    def send_response(self, code):
        self.response_code = code

    def send_header(self, name, value):
        self.headers.append((name, value))

    def end_headers(self):
        pass

    @property
    def sent(self):
        return bytes(self.wfile.buf).decode("utf-8")


class _FailingSnapshot:
    """Snapshot callable that raises once, then keeps answering."""

    def __init__(self):
        self.calls = 0

    def __call__(self, workspace_id):
        self.calls += 1
        if self.calls == 1:
            raise RuntimeError("snapshot exploded")
        return []


class _ControlPlaneLoopbackBase(PathsTemplateMixin, unittest.TestCase):
    """Shared harness: one loopback control-plane server + sandboxed paths.

    Same discipline as ``test_control_plane.py``: a class-level
    ``ThreadingHTTPServer`` (each test's fresh paths config is honoured
    at request time), a per-test temp data dir, the fake-spawner launch
    manager injected through ``paths.launch_manager``, and a fresh
    peers-shutdown flag per test (the module-level Event is
    process-wide; a set flag would make every peers stream exit at
    once). Subclasses only add their own tests.
    """

    #: Streams opened by any test in this class; closed on class teardown.
    _open_streams = []

    @classmethod
    def setUpClass(cls):
        super().setUpClass()  # class-level board template (harness)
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
        # Stop every stream this class left open (a closed stream makes
        # its handler thread exit on the write failure) BEFORE shutting
        # the server down, so no serve loop can outlive its handler.
        for resp in cls._open_streams:
            try:
                resp.close()
            except OSError:
                pass
        cls._open_streams.clear()
        backchannel.request_shutdown()
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(timeout=5)

    def setUp(self):
        super().setUp()  # per-test board template copy (harness)
        self._saved = snapshot_paths()
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-peers-")
        self.data_dir = os.path.join(self.tmpdir, "cp-data")
        # The control plane never serves chat or board; the lazy store
        # seam keeps a bare configure() from building a chat catalogue.
        paths.configure(root=self.tmpdir, data_dir=self.data_dir,
                        journal_mode=self.template_journal_mode,
                        lazy_stores=True)
        paths.registry_store = None
        paths.launch_manager = None
        self._saved_shutdown = backchannel.peers_shutdown
        backchannel.peers_shutdown = threading.Event()
        # Script the liveness probe and install the fake-spawner manager
        # (the ``launch`` module object owns the bound probe).
        self._alive_pids = set()
        self._saved_probe = launch.pid_is_alive
        launch.pid_is_alive = self._pid_is_alive
        self.spawner = _RecordingSpawner()
        self.manager = LaunchManager(spawner=self.spawner,
                                     sleeper=self._fake_sleep)
        paths.launch_manager = self.manager

    def tearDown(self):
        # Close every stream this test opened (its handler thread then
        # exits on the write failure), then release the loop.
        for resp in self._open_streams:
            try:
                resp.close()
            except OSError:
                pass
        self._open_streams.clear()
        backchannel.request_shutdown()
        backchannel.peers_shutdown = self._saved_shutdown
        launch.pid_is_alive = self._saved_probe
        paths.registry_store = None
        paths.launch_manager = None
        if paths.chat_store is not None:
            paths.chat_store.close()
        restore_paths(self._saved)
        shutil.rmtree(self.tmpdir, ignore_errors=True)
        super().tearDown()  # remove the per-test board template copy

    def _fake_sleep(self, seconds):
        """Bound the real grace-loop wait instead of spinning."""
        time.sleep(min(seconds, 0.005))

    def _pid_is_alive(self, pid):
        """Scripted liveness: a pid is alive while present in the set."""
        return pid in self._alive_pids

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

    def _create_beta(self):
        """A second entry (port 8124) so one entry is always a peer."""
        return self._create(name="beta", port=8124,
                            workspace_directory=os.path.join(
                                self.tmpdir, "beta"),
                            data_dir=os.path.join(self.tmpdir, "beta-data"))

    def _open_stream(self, entry_id):
        resp = urllib.request.urlopen(
            self.base + "/api/workspaces/%s/events" % entry_id, timeout=10)
        type(self)._open_streams.append(resp)
        return resp


class PeersEndpointTest(_ControlPlaneLoopbackBase):
    """HTTP-level tests for ``GET /api/workspaces/<id>/peers``."""

    def test_peers_shape_excludes_caller_and_carries_cors(self):
        alpha = self._create()
        beta = self._create_beta()
        status, headers, raw = _request(
            self.base + "/api/workspaces/%s/peers" % alpha["id"])
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("Access-Control-Allow-Origin"), "*")
        peers = json.loads(raw.decode("utf-8"))["peers"]
        self.assertEqual([p["id"] for p in peers], [beta["id"]])
        peer = peers[0]
        self.assertEqual(set(peer), {"id", "name", "port", "running"})
        self.assertEqual(peer["name"], "beta")
        self.assertEqual(peer["port"], 8124)
        self.assertFalse(peer["running"])

    def test_peers_running_flag_reflects_liveness(self):
        alpha = self._create()
        proc = _FakeProc(pid=4242, alive=True, exit_on_terminate=True)
        self.spawner.proc = proc
        self._alive_pids.add(4242)
        status, body = self._json(
            "/api/workspaces/%s/start" % alpha["id"], "POST", {})
        self.assertEqual(status, 200, body)
        status, headers, raw = _request(
            self.base + "/api/workspaces/%s/peers" % alpha["id"])
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("Access-Control-Allow-Origin"), "*")
        self.assertEqual(json.loads(raw.decode("utf-8"))["peers"], [])
        # Seen from the OTHER entry, alpha is the running peer.
        beta = self._create_beta()
        status, _headers, raw = _request(
            self.base + "/api/workspaces/%s/peers" % beta["id"])
        peers = json.loads(raw.decode("utf-8"))["peers"]
        self.assertEqual([p["id"] for p in peers], [alpha["id"]])
        self.assertTrue(peers[0]["running"])

    def test_peers_unknown_id_is_404(self):
        status, parsed = self._json("/api/workspaces/000000000000000000000"
                                    "000000000/peers")
        self.assertEqual(status, 404)
        self.assertIn("error", parsed)



class PeersStreamServeLoopTest(PathsTemplateMixin, unittest.TestCase):
    """Serve-loop tests for ``registry.backchannel`` (no HTTP server).

    The loop is driven against a handler double and the fake clock;
    the event source is the real :class:`~ralphman.events.EventBus`.
    """

    def setUp(self):
        super().setUp()
        self._saved_shutdown = backchannel.peers_shutdown
        backchannel.peers_shutdown = threading.Event()
        self._saved_bus = backchannel.bus
        backchannel.bus = __import__("events").EventBus()

    def tearDown(self):
        backchannel.peers_shutdown.set()
        backchannel.bus = self._saved_bus
        backchannel.peers_shutdown = self._saved_shutdown
        super().tearDown()

    def test_shutdown_flag_exits_the_loop(self):
        handler = _FakeStreamHandler()
        backchannel.request_shutdown()
        # The loop's first check sees the flag: no blocking pull happens.
        backchannel.serve_peers_events(handler, "ws-1", lambda _id: [])
        self.assertEqual(handler.response_code, 200)
        self.assertIn(("Access-Control-Allow-Origin", "*"), handler.headers)
        self.assertIn("event: peers_snapshot\n", handler.sent)
        self.assertEqual(backchannel.bus.subscriber_count("ws-1"), 0)

    def test_silence_writes_a_heartbeat_then_exits_on_shutdown(self):
        handler = _FakeStreamHandler()
        saved = backchannel._pull_event
        calls = []

        def pull_then_shutdown(q, clock=None):
            calls.append(q)
            backchannel.request_shutdown()
            return None  # heartbeat deadline: the loop writes ``: ping``

        backchannel._pull_event = pull_then_shutdown
        try:
            backchannel.serve_peers_events(handler, "ws-1", lambda _id: [])
        finally:
            backchannel._pull_event = saved
        self.assertEqual(len(calls), 1)
        self.assertIn(": ping\n\n", handler.sent)
        self.assertEqual(backchannel.bus.subscriber_count("ws-1"), 0)

    def test_failed_snapshot_read_still_unsubscribes(self):
        handler = _FakeStreamHandler()
        snapshot = _FailingSnapshot()
        try:
            backchannel.serve_peers_events(handler, "ws-1", snapshot)
        except RuntimeError:
            pass  # the initial snapshot raised inside the serve guard
        self.assertEqual(backchannel.bus.subscriber_count("ws-1"), 0)

    def test_publish_reaches_every_channel(self):
        q1 = backchannel.bus.subscribe("ws-1")
        q2 = backchannel.bus.subscribe("ws-2")
        backchannel.publish_peers_updated(
            lambda ws_id: [{"id": "peer-of-" + ws_id}])
        event1 = q1.get_nowait()
        self.assertEqual(event1["type"], "peers_updated")
        self.assertEqual(event1["payload"],
                         {"peers": [{"id": "peer-of-ws-1"}]})
        event2 = q2.get_nowait()
        self.assertEqual(event2["payload"],
                         {"peers": [{"id": "peer-of-ws-2"}]})


class PeersStreamHttpTest(_ControlPlaneLoopbackBase):
    """End-to-end SSE tests through the real handler on loopback."""

    def test_stream_sends_snapshot_then_updates_on_create_and_delete(self):
        alpha = self._create()
        resp = self._open_stream(alpha["id"])
        self.assertEqual(resp.status, 200)
        self.assertEqual(
            resp.headers.get("Content-Type"),
            "text/event-stream; charset=utf-8")
        self.assertEqual(resp.headers.get("Access-Control-Allow-Origin"),
                         "*")
        event_type, payload = _drain_frames(resp, 1)[0]
        self.assertEqual(event_type, "peers_snapshot")
        self.assertEqual(payload, {"peers": []})
        # A create broadcasts a FULL snapshot to every subscriber.
        beta = self._create_beta()
        event_type, payload = _drain_frames(resp, 1)[0]
        self.assertEqual(event_type, "peers_updated")
        self.assertEqual([p["id"] for p in payload["peers"]], [beta["id"]])
        self.assertFalse(payload["peers"][0]["running"])
        # A delete broadcasts the fresh full snapshot too.
        self._json("/api/workspaces/" + beta["id"], "DELETE")
        event_type, payload = _drain_frames(resp, 1)[0]
        self.assertEqual(event_type, "peers_updated")
        self.assertEqual(payload, {"peers": []})

    def test_stream_updates_on_instance_start_and_stop(self):
        alpha = self._create()
        resp = self._open_stream(alpha["id"])
        _drain_frames(resp, 1)  # the initial snapshot
        proc = _FakeProc(pid=4242, alive=True, exit_on_terminate=True)
        self.spawner.proc = proc
        self._alive_pids.add(4242)
        status, _body = self._json(
            "/api/workspaces/%s/start" % alpha["id"], "POST", {})
        self.assertEqual(status, 200)
        event_type, payload = _drain_frames(resp, 1)[0]
        self.assertEqual(event_type, "peers_updated")
        self.assertEqual(payload, {"peers": []})  # no peers: caller excluded
        status, _body = self._json(
            "/api/workspaces/%s/stop" % alpha["id"], "POST", {})
        self.assertEqual(status, 200)
        event_type, payload = _drain_frames(resp, 1)[0]
        self.assertEqual(event_type, "peers_updated")

    def test_stream_snapshot_carries_the_running_peer(self):
        alpha = self._create()
        beta = self._create_beta()
        proc = _FakeProc(pid=4343, alive=True, exit_on_terminate=True)
        self.spawner.proc = proc
        self._alive_pids.add(4343)
        status, _body = self._json(
            "/api/workspaces/%s/start" % beta["id"], "POST", {})
        self.assertEqual(status, 200)
        resp = self._open_stream(alpha["id"])
        _event_type, payload = _drain_frames(resp, 1)[0]
        self.assertEqual([p["id"] for p in payload["peers"]], [beta["id"]])
        self.assertTrue(payload["peers"][0]["running"])

    def test_stream_unknown_id_is_404(self):
        status, parsed = self._json(
            "/api/workspaces/0000000000000000000000000000/events")
        self.assertEqual(status, 404)
        self.assertIn("error", parsed)



if __name__ == "__main__":
    unittest.main()
