#!/usr/bin/env python3
"""Unit tests for the coordinator + system control endpoints.

Exercises ``POST /api/coordinator/start``, ``DELETE
/api/coordinator/stop``, ``POST /api/system/start``, ``POST
/api/system/stop``, and the coordinator's state in
``/api/scheduler/status`` through a real ThreadingHTTPServer on an
ephemeral port (the ``test_board_api.py`` pattern). ``paths.configure()``
points every runtime file at a temp dir, so the real ``data/`` folder is
never touched.

Run with:  python -m unittest ralphman.tests.test_coordinator_api -v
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

sys_path_hack = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, sys_path_hack)
sys.path.insert(0, os.path.join(sys_path_hack, "migrations"))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import coordinator  # noqa: E402
import events_log  # noqa: E402
import paths  # noqa: E402
import scheduler_service  # noqa: E402
import server  # noqa: E402

# Canonical snapshot list: every mutable ``paths`` attribute (see
# ``paths_snapshot.py``).
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from paths_snapshot import PATH_ATTRS as _PATH_ATTRS  # noqa: E402
from db_template import PathsTemplateMixin  # noqa: E402

#: ``serve_forever`` poll interval for the test HTTP server (see
#: ``test_board_api.py`` for the reasoning).
TEST_POLL_INTERVAL = 0.01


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
        # ``tools/sqlite_conn.py``); data isolation is unchanged. The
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
        if paths.scheduler is not None:
            paths.scheduler.stop()
        if paths.coordinator is not None:
            paths.coordinator.stop()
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
        self.assertIsNone(body["coordinator"]["currentFeatureId"])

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

    def test_stopped_coordinator_does_not_trigger_pipelines(self):
        store = paths.get_board_store()
        feature = store.create_feature("F", status="running")
        card = store.create_card("Goal", column="wip",
                                 feature_id=feature["id"])

        class FakeResult:
            """Stand-in for ralphman.agent.runner.AgentResult."""

            def __init__(self, status, error=""):
                self.status = status
                self.error = error
                self.iterations = 1
                self.steps = 1

        def fake_runner(goal_text, instructions, sink, settings,
                        cancel_event, **kwargs):
            """A review agent that finds nothing: a clean round."""
            return FakeResult("complete")

        # Build the coordinator with a fake agent runner so the pipeline
        # does not spawn real agent processes (tests may replace
        # ``paths.coordinator`` directly).
        paths.coordinator = coordinator.Coordinator(
            store, agent_runner=fake_runner, board_path=paths.BOARD_DB_FILE)

        # The coordinator is not running: the rollup transition happens
        # (the hook is the scheduler's), but no pipeline run is
        # triggered while the coordinator is stopped.
        paths.coordinator.on_card_done(
            store.move_card(card["id"], "done", reason="scheduler"))
        self.assertEqual(store.get_feature(feature["id"])["status"],
                         "reviewing")
        self.assertEqual(store.list_pipeline_runs(feature["id"]), [])

        # Starting the coordinator resumes: the pending round runs.
        status, body = _request(self.base + "/api/coordinator/start", "POST")
        self.assertEqual(status, 200)
        # Stop the housekeeping thread before driving ``run_pipeline``
        # inline on the main thread: the thread's periodic
        # ``refresh_attention`` reads the board DB, and a concurrent
        # journal-mode pragma on the main thread's connection can race
        # it for the exclusive lock (the flake this guards against).
        # ``stop()`` joins the thread, so no housekeeping pass is in
        # flight; the inline call then has the DB to itself. The
        # coordinator is restarted afterwards so ``tearDown``'s
        # ``stop()`` exercises the normal running path.
        paths.coordinator.stop()
        paths.coordinator.start()
        paths.coordinator.run_pipeline(feature["id"])
        runs = store.list_pipeline_runs(feature["id"])
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]["outcome"], "clean")
        self.assertEqual(store.get_feature(feature["id"])["status"],
                         "complete")

    def test_empty_review_pipeline_completes_without_model_call(self):
        store = paths.get_board_store()
        feature = store.create_feature("F", status="running")
        card = store.create_card("Goal", column="wip",
                                 feature_id=feature["id"])

        def failing_runner(*args, **kwargs):
            """The empty pipeline must never invoke the agent runner."""
            self.fail("agent runner invoked with an empty review pipeline")

        # An empty ``reviewPipeline``: the review-step loop does not
        # run, consolidation is skipped, and materialization finds no
        # proposals — the round finishes clean without a model call.
        paths.coordinator = coordinator.Coordinator(
            store, agent_runner=failing_runner,
            settings_provider=lambda: {"reviewPipeline": []},
            board_path=paths.BOARD_DB_FILE)

        paths.coordinator.on_card_done(
            store.move_card(card["id"], "done", reason="scheduler"))
        self.assertEqual(store.get_feature(feature["id"])["status"],
                         "reviewing")

        # Stop the housekeeping thread before driving ``run_pipeline``
        # inline (the journal-mode race pattern from the test above).
        paths.coordinator.stop()
        paths.coordinator.start()
        paths.coordinator.run_pipeline(feature["id"])

        runs = store.list_pipeline_runs(feature["id"])
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]["status"], "complete")
        self.assertEqual(runs[0]["outcome"], "clean")
        self.assertEqual(store.get_feature(feature["id"])["status"],
                         "complete")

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
        feature = store.create_feature("F", status="reviewing")
        # Give the feature a card in the ``failed`` column so the
        # settled rule in ``refresh_attention`` (clear the flag only
        # when no failed cards remain) keeps the recovery flag alive
        # across the housekeeping thread's periodic refreshes.
        store.create_card("stale card", column="failed",
                          feature_id=feature["id"])
        run_id = store.create_pipeline_run(feature["id"], 1)
        status, body = _request(self.base + "/api/system/start", "POST")
        self.assertEqual(status, 200)
        run = store.get_pipeline_run(run_id)
        self.assertEqual(run["status"], "failed")
        # Wait until the housekeeping thread is up (so at least one
        # refresh has run) before asserting the flag survived.
        deadline = time.time() + 10
        while time.time() < deadline:
            if paths.coordinator is not None and paths.coordinator.is_running:
                break
            time.sleep(TEST_POLL_INTERVAL)
        self.assertEqual(store.get_feature(feature["id"])["needs_attention"], 1)
        status, body = _request(self.base + "/api/system/stop", "DELETE")
        self.assertEqual(status, 200)


if __name__ == "__main__":
    unittest.main()
