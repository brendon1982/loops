#!/usr/bin/env python3
"""Unit tests for the coordinator + system control endpoints.

Exercises ``POST /api/coordinator/start``, ``DELETE
/api/coordinator/stop``, ``POST /api/system/start``, ``POST
/api/system/stop``, and the coordinator's state in
``/api/scheduler/status`` through a real ThreadingHTTPServer on an
ephemeral port (the ``test_board_api.py`` pattern). ``paths.configure()``
points every runtime file at a temp dir, so the real ``data/`` folder is
never touched.

Run with:  python -m unittest ralphman.tests.coordinator.test_coordinator_api -v
"""

import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

sys_path_hack = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..")
sys.path.insert(0, sys_path_hack)
sys.path.insert(0, os.path.join(sys_path_hack, "migrations"))

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import ralphman.coordinator  # noqa: E402
coordinator = ralphman.coordinator  # noqa: F811
import ralphman.events_log  # noqa: E402
events_log = ralphman.events_log  # noqa: F811
import ralphman.paths  # noqa: E402
paths = ralphman.paths  # noqa: F811
import ralphman.scheduler_service as scheduler_service  # noqa: E402
import ralphman.server  # noqa: E402
server = ralphman.server  # noqa: F811

# Canonical snapshot list: every mutable ``paths`` attribute (see
# ``paths_snapshot.py``).
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from paths_snapshot import PATH_ATTRS as _PATH_ATTRS  # noqa: E402
from db_template import PathsTemplateMixin  # noqa: E402

#: ``serve_forever`` poll interval for the test HTTP server (see
#: ``test_board_api.py`` for the reasoning).
TEST_POLL_INTERVAL = 0.01

#: ``paths`` slots that own background threads. ``system_start`` wires
#: them all; every one must be stopped before the sandboxed temp dir is
#: torn down, or its thread outlives the test and keeps touching the
#: deleted database (see ``docs/scheduler-thread-leak.md``).
_SYSTEM_SERVICES = ("watch_dispatcher", "chat_consumer",
                    "card_link_consumer", "scheduler", "coordinator")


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


class CoordinatorApiTest(PathsTemplateMixin, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # One HTTP server for the whole class (see ``test_board_api.py``
        # for the full rationale): the handler resolves the board store
        # through ``paths`` at request time, so each test's
        # ``paths.configure()`` is honoured by the shared server.
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0),
                                         server.RalphManHandler)
        cls.base = "http://127.0.0.1:%d" % cls.server.server_address[1]
        cls.thread = threading.Thread(
            target=cls.server.serve_forever,
            kwargs={"poll_interval": TEST_POLL_INTERVAL},
            daemon=True)
        cls.thread.start()
        # Class-level board template for the shared harness (see
        # ``db_template.PathsTemplateMixin``); must run before any test.
        super().setUpClass()

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    def setUp(self):
        super().setUp()
        self.tmpdir = tempfile.mkdtemp()
        self._orig = {name: getattr(paths, name) for name in _PATH_ATTRS}
        # ``journal_mode="OFF"`` is the test-only seam (see
        # ``tools/support/sqlite_conn.py``); data isolation is unchanged. The
        # shared harness (db_template.PathsTemplateMixin) builds one
        # pre-migrated board template per class; ``configure_paths()``
        # runs ``paths.configure()`` as before and swaps in a store
        # opened over a copy of the template.
        self.configure_paths(paths, root=self.tmpdir,
                             data_dir=os.path.join(self.tmpdir, "data"))
        # Point the durable event log at this test's board db
        # so publishes write durable rows into the throwaway database
        # instead of the real data/board.db.
        events_log.set_default_log(events_log.EventLog(
            paths.BOARD_DB_FILE, journal_mode="OFF"))

    def tearDown(self):
        events_log.set_default_log(None)
        # ``system_stop`` deliberately leaves the watch dispatcher's
        # consumer thread running (production keeps the process alive),
        # so every thread-owning ``paths`` slot is stopped here —
        # against this test's still-present sandbox db — before the
        # snapshot below is restored and the temp dir is removed. The
        # restore must NOT run first, or the live threads would be
        # dropped from every teardown path and keep polling the rmtree'd
        # temp dir (see ``docs/scheduler-thread-leak.md``).
        for name in _SYSTEM_SERVICES:
            service = getattr(paths, name)
            if service is not None:
                service.stop()
        # Leak guard: ``stop()`` joins with a bounded grace period and
        # then abandons the thread, so a service that ignored its stop
        # event would keep polling the sandbox db after rmtree below —
        # a failure only visible as a post-suite stderr traceback that
        # no runner verdict catches. ``stop()`` already granted the
        # grace window, so the extra join only catches threads that
        # finished within it and did not clear their slot yet.
        strays = []
        for name in _SYSTEM_SERVICES:
            service = getattr(paths, name)
            thread = getattr(service, "_thread", None)
            if thread is not None and thread.is_alive():
                thread.join(timeout=2.0)
                if thread.is_alive():
                    strays.append(thread.name)
        self.assertFalse(
            strays,
            "service threads outlived their sandbox (%s)" % ", ".join(strays))
        for name, value in self._orig.items():
            setattr(paths, name, value)
        if paths.chat_store is not None:
            paths.chat_store.close()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    # -- coordinator endpoints ------------------------------------------------

    def test_coordinator_start_stop_and_status(self):
        status, body = _request(self.base + "/api/scheduler/status")
        self.assertEqual(status, 200)
        self.assertIn("coordinator", body)
        self.assertFalse(body["coordinator"]["running"])

        status, body = _request(self.base + "/api/coordinator/start", "POST")
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        status, body = _request(self.base + "/api/scheduler/status")
        self.assertTrue(body["coordinator"]["running"])

        # Starting twice is a 409.
        status, body = _request(self.base + "/api/coordinator/start", "POST")
        self.assertEqual(status, 409)
        self.assertFalse(body["ok"])

        status, body = _request(self.base + "/api/coordinator/stop", "DELETE")
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        status, body = _request(self.base + "/api/scheduler/status")
        self.assertFalse(body["coordinator"]["running"])

        # Stopping when not running is a 409.
        status, body = _request(self.base + "/api/coordinator/stop", "DELETE")
        self.assertEqual(status, 409)
        self.assertFalse(body["ok"])

    # -- system endpoints ------------------------------------------------------

    def test_system_start_stop_starts_both_components(self):
        status, body = _request(self.base + "/api/system/start", "POST")
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        status, body = _request(self.base + "/api/scheduler/status")
        self.assertTrue(body["running"])
        self.assertTrue(body["coordinator"]["running"])

        # Stop is a DELETE (mirrors /api/scheduler/stop).
        status, body = _request(self.base + "/api/system/stop", "DELETE")
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        status, body = _request(self.base + "/api/scheduler/status")
        self.assertFalse(body["running"])
        self.assertFalse(body["coordinator"]["running"])

    def test_system_start_stop_is_idempotent(self):
        # Neither component is running: starting twice never 409s.
        status, body = _request(self.base + "/api/system/start", "POST")
        self.assertEqual(status, 200)
        status, body = _request(self.base + "/api/system/start", "POST")
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        status, body = _request(self.base + "/api/system/stop", "DELETE")
        self.assertEqual(status, 200)
        status, body = _request(self.base + "/api/system/stop", "DELETE")
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])

    def test_system_start_recovers_stale_reviewing_feature(self):
        store = paths.get_board_store()
        # The flag is set explicitly: ``reviewing`` remap no longer
        # flags the feature (the failed-card pipeline degradation is
        # retired), and the flag blocks the queue until the user acts.
        # Seed the stranded status through the recovery escape hatch:
        # ``reviewing`` is retired, so the ordinary create path no
        # longer writes it (a pre-removal database would hold it).
        feature = store.create_feature("F")
        feature = store.rewrite_feature_status(feature["id"], "reviewing")
        store.update_feature(feature["id"], needs_attention=1)
        # A card that is not ``done`` keeps the remap at ``running``
        # (work remains for the scheduler).
        store.create_card("stale card", column="wip",
                          feature_id=feature["id"])
        status, body = _request(self.base + "/api/system/start", "POST")
        self.assertEqual(status, 200)
        # Wait until the housekeeping thread is up (so at least one
        # refresh has run) before asserting the flag survived.
        deadline = time.time() + 10
        while time.time() < deadline:
            if paths.coordinator is not None and paths.coordinator.is_running:
                break
            time.sleep(TEST_POLL_INTERVAL)
        self.assertEqual(store.get_feature(feature["id"])["needs_attention"], 1)
        # Startup remap: a feature stranded in ``reviewing`` at
        # recovery goes back to ``running`` when a card is still
        # open (the failed-column card keeps the rollup from firing).
        self.assertEqual(store.get_feature(feature["id"])["status"], "running")
        status, body = _request(self.base + "/api/system/stop", "DELETE")
        self.assertEqual(status, 200)


if __name__ == "__main__":
    unittest.main()
