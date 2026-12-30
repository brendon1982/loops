#!/usr/bin/env python3
"""Unit tests for the feature API endpoints.

Mirrors the ``test_board_api.py`` pattern: a real ThreadingHTTPServer on
an ephemeral port with ``paths.configure()`` pointed at a temp dir.

Covers: GET/POST /api/board/features, GET/PUT/DELETE
/api/board/features/<id>, .../move (including the in-flight policy),
.../stop (scheduler cancel scoped to the feature's wip card),
.../history. (Card-creation tests with an explicit ``feature_id``
live with the card endpoints in ``test_board_api_cards.py``.)

Run with:  python -m unittest ralphman.tests.board.test_features_api -v
"""

import json
import os
import shutil
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

sys_path_hack = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..")
import sys
sys.path.insert(0, sys_path_hack)
sys.path.insert(0, os.path.join(sys_path_hack, "migrations"))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import events_log  # noqa: E402
import paths  # noqa: E402
import server  # noqa: E402
import scheduler as scheduler_module  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from db_template import PathsTemplateMixin  # noqa: E402

# Canonical snapshot list: every mutable ``paths`` attribute (see
# ``paths_snapshot.py``).
from paths_snapshot import PATH_ATTRS as _PATH_ATTRS  # noqa: E402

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


class _FakeResult:
    """Stand-in for ralphman.loop.engine.LoopResult in scheduler tests."""

    def __init__(self, status, error=""):
        self.status = status
        self.error = error
        self.iterations = 0
        self.final = ""


class FeaturesApiTest(PathsTemplateMixin, unittest.TestCase):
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
        if paths.scheduler is not None:
            paths.scheduler.stop()
        for name, value in self._orig.items():
            setattr(paths, name, value)
        if paths.chat_store is not None:
            paths.chat_store.close()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    # -- helpers -----------------------------------------------------------

    def _create_feature(self, title="Feature", description="", status=None):
        body = {"title": title, "description": description}
        if status is not None:
            body["status"] = status
        status_code, result = _request(self.base + "/api/board/features",
                                       "POST", body)
        self.assertEqual(status_code, 201, result)
        return result

    def _create_card(self, title="Card", feature_id=None):
        body = {"title": title}
        if feature_id is not None:
            body["feature_id"] = feature_id
        status, result = _request(self.base + "/api/board/cards", "POST",
                                  body)
        self.assertEqual(status, 201, result)
        return result

    def _move_feature(self, feature_id, status=None, position=None):
        body = {}
        if status is not None:
            body["status"] = status
        if position is not None:
            body["position"] = position
        return _request(self.base + "/api/board/features/%s/move" % feature_id,
                        "POST", body)

    def _start_fake_scheduler(self, result_status="stopped"):
        """Start a scheduler with a fake runner; wait until it runs a loop."""
        started = threading.Event()

        def fake_runner(card_arg, cancel_event, force_progress_event=None):
            started.set()
            cancel_event.wait(timeout=5)
            return _FakeResult(result_status)

        paths.scheduler = scheduler_module.Scheduler(
            paths.get_board_store(), fake_runner, poll_interval=0.05)
        paths.scheduler.start()
        self.assertTrue(started.wait(timeout=10),
                        "fake scheduler never started the loop")

    # -- GET /api/board/features ---------------------------------------------

    def test_list_features_empty(self):
        status, body = _request(self.base + "/api/board/features")
        self.assertEqual(status, 200)
        self.assertEqual(body["features"], [])

    def test_list_features_with_cards(self):
        feature = self._create_feature("Login flow", "the flow")
        card = self._create_card("Goal one", feature_id=feature["id"])
        status, body = _request(self.base + "/api/board/features")
        self.assertEqual(status, 200)
        self.assertEqual(len(body["features"]), 1)
        entry = body["features"][0]
        self.assertEqual(entry["id"], feature["id"])
        self.assertEqual(entry["status"], "draft")
        self.assertEqual(entry["needs_attention"], 0)
        self.assertEqual(entry["cards"],
                         [{"id": card["id"], "title": "Goal one",
                           "column": "backlog"}])

    # -- POST /api/board/features --------------------------------------------

    def test_create_feature_happy_path(self):
        feature = self._create_feature("Fix the bug", "details here")
        self.assertEqual(feature["title"], "Fix the bug")
        self.assertEqual(feature["description"], "details here")
        self.assertEqual(feature["status"], "draft")
        self.assertEqual(feature["needs_attention"], 0)
        # A create history row exists.
        status, body = _request(
            self.base + "/api/board/features/%s/history" % feature["id"])
        self.assertEqual(status, 200)
        self.assertEqual(len(body["history"]), 1)
        self.assertEqual(body["history"][0]["reason"], "create")
        self.assertIsNone(body["history"][0]["from_column"])
        self.assertEqual(body["history"][0]["to_column"], "draft")

    def test_create_feature_publishes_exactly_one_durable_event(self):
        # The store is the single publisher: the HTTP create path must
        # emit exactly one feature_created row (no duplicate publish).
        feature = self._create_feature("Only once")
        rows = [row for row in events_log.read_events(
            "create-event-test", channel="board")
            if row["type"] == "feature_created"]
        self.assertEqual(len(rows), 1)
        payload = rows[0]["payload"]
        self.assertEqual(payload["type"], "feature_created")
        self.assertEqual(payload["feature"]["id"], feature["id"])
        self.assertNotIn("chatId", payload)

    def test_create_feature_empty_title_is_400(self):
        status, body = _request(self.base + "/api/board/features", "POST",
                                {"title": "   "})
        self.assertEqual(status, 400)
        self.assertIn("title", body["error"].lower())

    def test_create_feature_invalid_status_is_400(self):
        status, _ = _request(self.base + "/api/board/features", "POST",
                             {"title": "T", "status": "nope"})
        self.assertEqual(status, 400)

    def test_create_feature_non_string_fields_are_400(self):
        for field in ("title", "description", "status"):
            status, _ = _request(self.base + "/api/board/features", "POST",
                                 {field: 42})
            self.assertEqual(status, 400, field)

    # -- GET /api/board/features/<id> -----------------------------------------

    def test_get_feature_returns_record_and_cards(self):
        feature = self._create_feature("T", "D")
        card = self._create_card("C", feature_id=feature["id"])
        status, body = _request(
            self.base + "/api/board/features/%s" % feature["id"])
        self.assertEqual(status, 200)
        self.assertEqual(body["id"], feature["id"])
        self.assertEqual(body["title"], "T")
        self.assertEqual(body["cards"][0]["id"], card["id"])

    def test_get_feature_unknown_id_is_404(self):
        status, _ = _request(
            self.base + "/api/board/features/%s" % UNKNOWN_ID)
        self.assertEqual(status, 404)

    def test_get_feature_malformed_id_is_404(self):
        status, _ = _request(
            self.base + "/api/board/features/not-an-id")
        self.assertEqual(status, 404)

    def test_get_feature_unknown_subpath_is_404(self):
        feature = self._create_feature()
        status, _ = _request(
            self.base + "/api/board/features/%s/bogus" % feature["id"])
        self.assertEqual(status, 404)

    # -- PUT /api/board/features/<id> -----------------------------------------

    def test_update_feature_fields(self):
        feature = self._create_feature("Old", "old desc")
        status, body = _request(
            self.base + "/api/board/features/%s" % feature["id"], "PUT",
            {"title": "New", "description": "new desc"})
        self.assertEqual(status, 200)
        self.assertEqual(body["title"], "New")
        self.assertEqual(body["description"], "new desc")

    def test_update_feature_status_writes_history(self):
        feature = self._create_feature()
        status, body = _request(
            self.base + "/api/board/features/%s" % feature["id"], "PUT",
            {"status": "running"})
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "running")
        status, body = _request(
            self.base + "/api/board/features/%s/history" % feature["id"])
        self.assertEqual(status, 200)
        self.assertEqual(len(body["history"]), 2)
        self.assertEqual(body["history"][1]["reason"], "status")
        self.assertEqual(body["history"][1]["from_column"], "draft")
        self.assertEqual(body["history"][1]["to_column"], "running")

    def test_update_feature_unknown_is_404(self):
        status, _ = _request(
            self.base + "/api/board/features/%s" % UNKNOWN_ID, "PUT",
            {"title": "Nope"})
        self.assertEqual(status, 404)

    def test_update_feature_non_string_field_is_400(self):
        feature = self._create_feature()
        status, _ = _request(
            self.base + "/api/board/features/%s" % feature["id"], "PUT",
            {"title": 42})
        self.assertEqual(status, 400)

    # -- DELETE /api/board/features/<id> --------------------------------------

    def test_delete_feature_cascades_non_done_cards(self):
        feature = self._create_feature()
        open_card = self._create_card("Open", feature_id=feature["id"])
        done_card = self._create_card("Done", feature_id=feature["id"])
        store = paths.get_board_store()
        store.move_card(done_card["id"], "done", reason="user")
        status, body = _request(
            self.base + "/api/board/features/%s" % feature["id"], "DELETE")
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        # The open card is gone; the done card survives, unscoped.
        status, _ = _request(
            self.base + "/api/board/cards/%s" % open_card["id"])
        self.assertEqual(status, 404)
        status, kept = _request(
            self.base + "/api/board/cards/%s" % done_card["id"])
        self.assertEqual(status, 200)
        self.assertIsNone(kept["feature_id"])
        status, _ = _request(
            self.base + "/api/board/features/%s" % feature["id"])
        self.assertEqual(status, 404)

    def test_delete_feature_history_survives(self):
        feature = self._create_feature()
        status, _ = _request(
            self.base + "/api/board/features/%s" % feature["id"], "DELETE")
        self.assertEqual(status, 200)
        status, body = _request(
            self.base + "/api/board/features/%s/history" % feature["id"])
        self.assertEqual(status, 200)
        self.assertEqual(len(body["history"]), 1)

    def test_delete_feature_unknown_is_404(self):
        status, _ = _request(
            self.base + "/api/board/features/%s" % UNKNOWN_ID, "DELETE")
        self.assertEqual(status, 404)

    # -- POST /api/board/features/<id>/move -----------------------------------

    def test_move_feature_status_writes_history(self):
        feature = self._create_feature()
        status, body = self._move_feature(feature["id"], status="running")
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "running")
        status, body = _request(
            self.base + "/api/board/features/%s/history" % feature["id"])
        self.assertEqual(status, 200)
        self.assertEqual(body["history"][-1]["reason"], "status")

    def test_move_feature_attention_status_is_400(self):
        # ``attention`` is retired (flag-only now): moving to it is
        # rejected like any other invalid status.
        feature = self._create_feature()
        status, _ = self._move_feature(feature["id"], status="attention")
        self.assertEqual(status, 400)

    def test_move_feature_position_reorders_without_history(self):
        feature = self._create_feature("A")
        other = self._create_feature("B")
        before = _request(
            self.base + "/api/board/features/%s/history" % feature["id"])
        self.assertEqual(before[0], 200)
        status, body = self._move_feature(feature["id"],
                                          position=other["position"] + 10)
        self.assertEqual(status, 200)
        self.assertGreater(body["position"], other["position"])
        after = _request(
            self.base + "/api/board/features/%s/history" % feature["id"])
        self.assertEqual(after[1], before[1])  # no new history row

    def test_move_feature_invalid_status_is_400(self):
        feature = self._create_feature()
        status, _ = self._move_feature(feature["id"], status="nowhere")
        self.assertEqual(status, 400)

    def test_move_feature_unknown_is_404(self):
        status, _ = self._move_feature(UNKNOWN_ID, status="todo")
        self.assertEqual(status, 404)

    def test_move_feature_non_string_status_is_400(self):
        feature = self._create_feature()
        status, _ = _request(
            self.base + "/api/board/features/%s/move" % feature["id"],
            "POST", {"status": 42})
        self.assertEqual(status, 400)

    def test_move_running_feature_with_loop_in_flight_is_409(self):
        feature = self._create_feature()
        card = self._create_card("Goal", feature_id=feature["id"])
        store = paths.get_board_store()
        store.update_feature(feature["id"], status="running")
        store.move_card(card["id"], "todo", reason="user")
        try:
            self._start_fake_scheduler()
            status, body = self._move_feature(feature["id"],
                                              status="complete")
            self.assertEqual(status, 409)
            self.assertIn("stop", body["error"].lower())
        finally:
            paths.scheduler.stop()
            paths.scheduler = None

    def test_move_running_feature_without_loop_is_allowed(self):
        feature = self._create_feature()
        store = paths.get_board_store()
        store.update_feature(feature["id"], status="running")
        status, body = self._move_feature(feature["id"], status="complete")
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "complete")

    # -- POST /api/board/features/<id>/stop -----------------------------------

    def test_stop_feature_without_scheduler_is_409(self):
        feature = self._create_feature()
        status, body = _request(
            self.base + "/api/board/features/%s/stop" % feature["id"],
            "POST")
        self.assertEqual(status, 409)
        self.assertFalse(body["ok"])

    def test_stop_feature_running_loop_is_200(self):
        feature = self._create_feature()
        card = self._create_card("Goal", feature_id=feature["id"])
        store = paths.get_board_store()
        store.update_feature(feature["id"], status="running")
        store.move_card(card["id"], "todo", reason="user")
        try:
            self._start_fake_scheduler()
            status, body = _request(
                self.base + "/api/board/features/%s/stop" % feature["id"],
                "POST")
            self.assertEqual(status, 200)
            self.assertTrue(body["ok"])
        finally:
            paths.scheduler.stop()
            paths.scheduler = None

    def test_stop_feature_other_feature_loop_is_409(self):
        feature = self._create_feature("Mine")
        other = self._create_feature("Theirs")
        card = self._create_card("Goal", feature_id=other["id"])
        store = paths.get_board_store()
        store.move_card(card["id"], "todo", reason="user")
        try:
            self._start_fake_scheduler()
            status, body = _request(
                self.base + "/api/board/features/%s/stop" % feature["id"],
                "POST")
            self.assertEqual(status, 409)
            self.assertFalse(body["ok"])
        finally:
            paths.scheduler.stop()
            paths.scheduler = None

    def test_stop_feature_unknown_is_404(self):
        status, _ = _request(
            self.base + "/api/board/features/%s/stop" % UNKNOWN_ID, "POST")
        self.assertEqual(status, 404)

    # -- GET /api/board/features/<id>/history ---------------------------------

    def test_feature_history_oldest_first(self):
        feature = self._create_feature()
        self._move_feature(feature["id"], status="running")
        self._move_feature(feature["id"], status="complete")
        status, body = _request(
            self.base + "/api/board/features/%s/history" % feature["id"])
        self.assertEqual(status, 200)
        history = body["history"]
        self.assertEqual([h["to_column"] for h in history],
                         ["draft", "running", "complete"])
        self.assertEqual([h["reason"] for h in history],
                         ["create", "status", "status"])
        ids = [h["id"] for h in history]
        self.assertEqual(ids, sorted(ids))  # oldest first

    def test_feature_history_unknown_is_empty(self):
        # History survives feature deletion by design (mirrors card history).
        status, body = _request(
            self.base + "/api/board/features/%s/history" % UNKNOWN_ID)
        self.assertEqual(status, 200)
        self.assertEqual(body["history"], [])


if __name__ == "__main__":
    unittest.main()
