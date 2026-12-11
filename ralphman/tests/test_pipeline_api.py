#!/usr/bin/env python3
"""Unit tests for the pipeline API endpoints (goal 16).

Mirrors the ``test_features_api.py`` pattern: a real ThreadingHTTPServer
on an ephemeral port with ``paths.configure()`` pointed at a temp dir.

Covers: GET /api/board/features/<id>/pipeline (runs newest-first with
steps and proposals), GET .../pipeline/runs/<run>/steps/<step>/events
(paging, bad ints, 404s), and the ``feature-<id>`` SSE channel
(validation plus live pipeline publishes on both the feature channel
and the board-channel mirror).

Run with:  python -m unittest ralphman.tests.test_pipeline_api -v
"""

import io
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
import sys
sys.path.insert(0, sys_path_hack)
sys.path.insert(0, os.path.join(sys_path_hack, "migrations"))

import board_api  # noqa: E402
import events as event_bus_module  # noqa: E402
import events_log  # noqa: E402
import paths  # noqa: E402
import server  # noqa: E402
import sse  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from db_template import PathsTemplateMixin  # noqa: E402

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", ".."))
from tools.test_db import inspect_connect  # noqa: E402

_PATH_ATTRS = ("ROOT_DIR", "GOALS_DIR", "RUNS_DIR", "FEEDER_SCRIPT",
               "FEEDER_LOG", "FEEDER_PID_FILE", "LOOP_PID_FILE",
               "INSTANCE",
               "DATA_DIR", "CHAT_DB_FILE", "chat_store",
               "settings_store", "BOARD_DB_FILE", "board_store",
               "scheduler")

#: A syntactically valid but nonexistent feature id (32 hex chars).
UNKNOWN_ID = "0123456789abcdef0123456789abcdef"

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


class FakeWFile(io.BytesIO):
    """A wfile that records everything written to it."""

    def flush(self):
        pass


class FakeHandler:
    """Minimal stand-in for RalphManHandler for ``_serve_sse``."""

    def __init__(self, path, wfile=None):
        self.path = path
        self.wfile = wfile if wfile is not None else FakeWFile()
        self.close_connection = False
        self.error_status = None
        self.error_message = None

    def send_response(self, status):
        pass

    def send_header(self, name, value):
        pass

    def end_headers(self):
        pass

    def _send_error_json(self, message, status=400):
        self.error_status = status
        self.error_message = message

    def _validate_sse_channel(self, channel):
        return server.RalphManHandler._validate_sse_channel(self, channel)


class PipelineApiTest(PathsTemplateMixin, unittest.TestCase):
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
        # Point the durable event log (goal 27) at this test's board db
        # so publishes write durable rows into the throwaway database
        # instead of the real data/board.db.
        events_log.set_default_log(events_log.EventLog(
            paths.BOARD_DB_FILE, journal_mode="OFF"))
        self._saved_heartbeat = sse.SSE_HEARTBEAT_SECONDS
        sse.SSE_HEARTBEAT_SECONDS = 0.05
        sse.sse_shutdown.clear()

    def tearDown(self):
        events_log.set_default_log(None)
        sse.sse_shutdown.set()
        sse.SSE_HEARTBEAT_SECONDS = self._saved_heartbeat
        for name, value in self._orig.items():
            setattr(paths, name, value)
        if paths.chat_store is not None:
            paths.chat_store.close()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    # -- helpers -----------------------------------------------------------

    def _create_feature(self, title="Feature"):
        status, result = _request(self.base + "/api/board/features", "POST",
                                  {"title": title})
        self.assertEqual(status, 201, result)
        return result

    def _seed_run(self, feature_id, round_number, status="complete",
                  outcome=None, steps=None):
        """Create a pipeline run (optionally with finished steps).

        ``steps`` is a list of ``(name, step_status)`` tuples; each step
        is finished with ``tokens=100`` and ``steps=2``. Returns the run
        id.
        """
        store = paths.get_board_store()
        run_id = store.create_pipeline_run(feature_id, round_number)
        for name, step_status in (steps or []):
            step_id = store.create_pipeline_step(run_id, name, "prompt")
            store.finish_pipeline_step(run_id, step_id, step_status,
                                       tokens=100, steps=2)
        store.finish_pipeline_run(run_id, status, outcome)
        return run_id

    def _write_event(self, run_id, step_id, kind="step", payload=None,
                     iteration=1, step=0):
        """Insert one ``pipeline_events`` row directly with sqlite."""
        conn = inspect_connect(paths.BOARD_DB_FILE)
        try:
            conn.execute(
                "INSERT INTO pipeline_events (run_id, step_id, iteration, "
                "kind, step, payload, created) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (run_id, step_id, iteration, kind, step,
                 json.dumps(payload or {"x": 1}), time.time()))
            conn.commit()
        finally:
            conn.close()

    def _pipeline_url(self, feature_id):
        return self.base + "/api/board/features/%s/pipeline" % feature_id

    def _events_url(self, feature_id, run_id, step_id, query=""):
        return (self.base + "/api/board/features/%s/pipeline/runs/%s"
                "/steps/%s/events%s" % (feature_id, run_id, step_id, query))

    # -- GET .../pipeline ----------------------------------------------------

    def test_pipeline_empty_for_new_feature(self):
        feature = self._create_feature()
        status, body = _request(self._pipeline_url(feature["id"]))
        self.assertEqual(status, 200)
        self.assertEqual(body["featureId"], feature["id"])
        self.assertEqual(body["runs"], [])

    def test_pipeline_runs_newest_first_with_steps_and_proposals(self):
        feature = self._create_feature()
        run1 = self._seed_run(feature["id"], 1, status="complete",
                              outcome="2 findings -> 2 goals",
                              steps=[("review", "complete"),
                                     ("consolidate", "complete")])
        run2 = self._seed_run(feature["id"], 2, status="running")
        store = paths.get_board_store()
        proposal_id = store.record_proposal(
            feature["id"], run1, "Add retry", body="body text",
            rationale="flaky network")
        card = _request(self.base + "/api/board/cards", "POST",
                        {"title": "Add retry", "feature_id": feature["id"]})
        self.assertEqual(card[0], 201)
        store.mark_proposal_materialized(proposal_id, card[1]["id"])

        status, body = _request(self._pipeline_url(feature["id"]))
        self.assertEqual(status, 200)
        self.assertEqual(body["featureId"], feature["id"])
        runs = body["runs"]
        self.assertEqual([r["round"] for r in runs], [2, 1])  # newest first
        self.assertEqual(runs[0]["id"], run2)
        self.assertEqual(runs[0]["status"], "running")
        self.assertEqual(runs[1]["id"], run1)
        self.assertEqual(runs[1]["status"], "complete")
        self.assertEqual(runs[1]["outcome"], "2 findings -> 2 goals")
        self.assertIsNotNone(runs[1]["started"])
        self.assertIsNotNone(runs[1]["finished"])
        # Steps in execution order with the API shape.
        steps = runs[1]["steps"]
        self.assertEqual([s["name"] for s in steps],
                         ["review", "consolidate"])
        self.assertEqual(steps[0]["status"], "complete")
        self.assertEqual(steps[0]["tokens"], 100)
        self.assertEqual(steps[0]["steps"], 2)
        self.assertIsNone(steps[0]["error"])
        self.assertNotIn("system_prompt", steps[0])
        # Proposals attach to their run.
        proposals = runs[1]["proposals"]
        self.assertEqual(len(proposals), 1)
        self.assertEqual(proposals[0]["title"], "Add retry")
        self.assertEqual(proposals[0]["body"], "body text")
        self.assertEqual(proposals[0]["rationale"], "flaky network")
        self.assertEqual(proposals[0]["status"], "materialized")
        self.assertEqual(proposals[0]["materialized_card_id"],
                         card[1]["id"])
        self.assertEqual(runs[0]["proposals"], [])

    def test_pipeline_unknown_feature_is_404(self):
        status, _ = _request(self._pipeline_url(UNKNOWN_ID))
        self.assertEqual(status, 404)

    def test_pipeline_malformed_feature_id_is_404(self):
        status, _ = _request(
            self.base + "/api/board/features/not-an-id/pipeline")
        self.assertEqual(status, 404)

    def test_pipeline_step_events_unknown_run_is_404(self):
        feature = self._create_feature()
        status, body = _request(self._events_url(feature["id"], 999, 1))
        self.assertEqual(status, 404)
        self.assertIn("run", body["error"].lower())

    def test_pipeline_step_events_unknown_step_is_404(self):
        feature = self._create_feature()
        run_id = self._seed_run(feature["id"], 1)
        status, body = _request(self._events_url(feature["id"], run_id, 999))
        self.assertEqual(status, 404)
        self.assertIn("step", body["error"].lower())

    def test_pipeline_step_events_non_integer_ids_are_404(self):
        feature = self._create_feature()
        status, _ = _request(
            self._events_url(feature["id"], "abc", 1))
        self.assertEqual(status, 404)

    # -- GET .../pipeline/runs/<run>/steps/<step>/events ---------------------

    def test_step_events_shape_and_order(self):
        feature = self._create_feature()
        run_id = self._seed_run(feature["id"], 1,
                                steps=[("review", "complete")])
        step_id = paths.get_board_store().list_pipeline_steps(run_id)[0]["id"]
        self._write_event(run_id, step_id, kind="iteration",
                          payload={"note": "first"})
        self._write_event(run_id, step_id, kind="tool",
                          payload={"note": "second"})
        status, body = _request(self._events_url(feature["id"], run_id,
                                                 step_id))
        self.assertEqual(status, 200)
        self.assertEqual(body["runId"], run_id)
        self.assertEqual(body["stepId"], step_id)
        self.assertEqual(body["afterSeq"], 0)
        events = body["events"]
        self.assertEqual([e["payload"]["note"] for e in events],
                         ["first", "second"])
        self.assertEqual(events[0]["kind"], "iteration")
        self.assertEqual(events[1]["kind"], "tool")
        self.assertEqual(body["lastSeq"], events[-1]["seq"])
        self.assertLess(events[0]["seq"], events[1]["seq"])

    def test_step_events_paging_after_seq_and_limit(self):
        feature = self._create_feature()
        run_id = self._seed_run(feature["id"], 1,
                                steps=[("review", "complete")])
        step_id = paths.get_board_store().list_pipeline_steps(run_id)[0]["id"]
        for i in range(5):
            self._write_event(run_id, step_id, payload={"i": i})
        # limit=2 from the start.
        status, body = _request(self._events_url(
            feature["id"], run_id, step_id, "?limit=2"))
        self.assertEqual(status, 200)
        self.assertEqual([e["payload"]["i"] for e in body["events"]], [0, 1])
        self.assertEqual(body["lastSeq"], body["events"][-1]["seq"])
        # after_seq resumes after the last seen seq.
        after = body["lastSeq"]
        status, body = _request(self._events_url(
            feature["id"], run_id, step_id, "?after_seq=%d" % after))
        self.assertEqual(status, 200)
        self.assertEqual([e["payload"]["i"] for e in body["events"]],
                         [2, 3, 4])
        self.assertEqual(body["afterSeq"], after)

    def test_step_events_empty_transcript(self):
        feature = self._create_feature()
        run_id = self._seed_run(feature["id"], 1,
                                steps=[("review", "complete")])
        step_id = paths.get_board_store().list_pipeline_steps(run_id)[0]["id"]
        status, body = _request(self._events_url(feature["id"], run_id,
                                                 step_id))
        self.assertEqual(status, 200)
        self.assertEqual(body["events"], [])
        self.assertEqual(body["lastSeq"], 0)

    def test_step_events_bad_query_ints_are_400(self):
        feature = self._create_feature()
        run_id = self._seed_run(feature["id"], 1,
                                steps=[("review", "complete")])
        step_id = paths.get_board_store().list_pipeline_steps(run_id)[0]["id"]
        for query in ("?after_seq=abc", "?limit=abc", "?after_seq=-1",
                      "?limit=-1"):
            status, _ = _request(
                self._events_url(feature["id"], run_id, step_id, query))
            self.assertEqual(status, 400, query)

    def test_step_events_only_returns_rows_for_the_step(self):
        feature = self._create_feature()
        run_id = self._seed_run(feature["id"], 1,
                                steps=[("review", "complete"),
                                       ("consolidate", "complete")])
        steps = paths.get_board_store().list_pipeline_steps(run_id)
        review_id, consolidate_id = steps[0]["id"], steps[1]["id"]
        self._write_event(run_id, review_id, payload={"who": "review"})
        self._write_event(run_id, consolidate_id, payload={"who": "cons"})
        status, body = _request(self._events_url(feature["id"], run_id,
                                                 review_id))
        self.assertEqual(status, 200)
        self.assertEqual([e["payload"]["who"] for e in body["events"]],
                         ["review"])

    # -- feature-<id> SSE channel --------------------------------------------

    def _run_handler(self, handler):
        thread = threading.Thread(target=server.RalphManHandler._serve_sse,
                                  args=(handler,), daemon=True)
        thread.start()
        return thread

    def _wait_subscribed(self, channel, timeout=5.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if event_bus_module.bus.subscriber_count(channel) >= 1:
                return True
            time.sleep(0.01)
        return False

    def _wait_for(self, predicate, timeout=5.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return True
            time.sleep(0.02)
        return False

    def test_feature_channel_is_valid(self):
        feature = self._create_feature()
        channel = "feature-%s" % feature["id"]
        handler = FakeHandler("/api/events?channel=%s" % channel)
        thread = self._run_handler(handler)
        try:
            self.assertTrue(self._wait_subscribed(channel))
            self.assertIsNone(handler.error_status)
        finally:
            sse.sse_shutdown.set()
            thread.join(timeout=5)
        self.assertEqual(
            event_bus_module.bus.subscriber_count(channel), 0)

    def test_unknown_feature_channel_is_404(self):
        handler = FakeHandler("/api/events?channel=feature-%s" % UNKNOWN_ID)
        server.RalphManHandler._serve_sse(handler)
        self.assertEqual(handler.error_status, 404)

    def test_malformed_feature_channel_is_404(self):
        handler = FakeHandler("/api/events?channel=feature-not-an-id")
        server.RalphManHandler._serve_sse(handler)
        self.assertEqual(handler.error_status, 404)

    def test_feature_channel_receives_pipeline_publishes(self):
        feature = self._create_feature()
        channel = "feature-%s" % feature["id"]
        wfile = FakeWFile()
        handler = FakeHandler("/api/events?channel=%s" % channel, wfile)
        thread = self._run_handler(handler)
        try:
            self.assertTrue(self._wait_subscribed(channel))
            board_api._publish_pipeline(
                feature["id"], "pipeline_run_started", {"runId": 1})
            board_api._publish_pipeline(
                feature["id"], "pipeline_step_finished",
                {"runId": 1, "stepId": 2, "status": "complete"})
            board_api._publish_pipeline(
                feature["id"], "pipeline_run_finished",
                {"runId": 1, "status": "complete",
                 "outcome": "2 findings -> 2 goals"})
            board_api._publish_pipeline(
                feature["id"], "proposal_materialized",
                {"proposalId": 3, "cardId": "abc"})
            self.assertTrue(self._wait_for(
                lambda: all(tag in wfile.getvalue() for tag in (
                    b"event: pipeline_run_started",
                    b"event: pipeline_step_finished",
                    b"event: pipeline_run_finished",
                    b"event: proposal_materialized"))))
        finally:
            sse.sse_shutdown.set()
            thread.join(timeout=5)
        data = wfile.getvalue()
        self.assertIn(b"event: pipeline_run_started", data)
        self.assertIn(b"event: pipeline_step_finished", data)
        self.assertIn(b"event: pipeline_run_finished", data)
        self.assertIn(b"event: proposal_materialized", data)
        self.assertIn(b"2 findings -> 2 goals", data)
        self.assertEqual(
            event_bus_module.bus.subscriber_count(channel), 0)

    def test_board_channel_mirrors_pipeline_publishes(self):
        feature = self._create_feature()
        wfile = FakeWFile()
        handler = FakeHandler("/api/events?channel=board", wfile)
        thread = self._run_handler(handler)
        try:
            self.assertTrue(self._wait_subscribed("board"))
            board_api._publish_pipeline(
                feature["id"], "pipeline_run_started", {"runId": 7})
            self.assertTrue(self._wait_for(
                lambda: b"event: pipeline_run_started" in wfile.getvalue()))
        finally:
            sse.sse_shutdown.set()
            thread.join(timeout=5)
        data = wfile.getvalue()
        # The board mirror wraps the payload as {type, data}.
        self.assertIn(b'"type": "pipeline_run_started"', data)
        self.assertIn(b'"data": {"runId": 7}', data)


if __name__ == "__main__":
    unittest.main()
