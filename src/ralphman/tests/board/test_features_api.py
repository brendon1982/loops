#!/usr/bin/env python3
"""Unit tests for the feature API endpoints.

Mirrors the ``test_board_api.py`` pattern: a real ThreadingHTTPServer on
an ephemeral port, with the shared harness (``features_api_helpers``)
pointing ``paths`` at a temp dir per test.

Covers: GET/POST /api/board/features, GET/PUT/DELETE
/api/board/features/<id>, .../move (including the in-flight policy),
.../stop (scheduler cancel scoped to the feature's wip card),
.../history. (Card-creation tests with an explicit ``feature_id``
live with the card endpoints in ``test_board_api_cards.py``.)

Run with:  python -m unittest ralphman.tests.board.test_features_api -v
"""

import os
import sys
import unittest

sys_path_hack = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..")
sys.path.insert(0, sys_path_hack)
sys.path.insert(0, os.path.join(sys_path_hack, "migrations"))

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import ralphman.events_log  # noqa: E402
events_log = ralphman.events_log  # noqa: F811
import ralphman.paths  # noqa: E402
paths = ralphman.paths  # noqa: F811

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from features_api_helpers import (  # noqa: E402
    FeaturesApiTestCase,
    _request,
)

#: A syntactically valid but nonexistent feature id (32 hex chars).
UNKNOWN_ID = "0123456789abcdef0123456789abcdef"


class FeaturesApiTest(FeaturesApiTestCase):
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
                           "column": "backlog", "blocked": False}])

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

    def test_get_feature_cards_in_predicted_run_order_with_blocked_flag(self):
        # The cards list is the predicted run order (the store's
        # ``run_order_for_feature``), not board order: wip first, then
        # ready todo cards, then blocked chains (dependency before
        # dependent), done/failed last; every card carries the
        # scheduler's ``blocked`` flag.
        feature = self._create_feature()
        store = paths.get_board_store()
        fid = feature["id"]
        cards = {name: self._create_card(name, feature_id=fid)
                 for name in ("blocked", "dep", "lonely", "done1",
                              "failed1", "running")}
        # Board order: running and blocked/dep sit in todo first, so
        # the chain sinks below them; ready is created at a lower
        # position than done1/failed1 in the same terminal column to
        # prove the terminal group orders by column rank (done before
        # failed) and board order, not raw position.
        store.move_card(cards["running"]["id"], "wip", reason="scheduler")
        store.move_card(cards["done1"]["id"], "done", reason="user")
        store.move_card(cards["failed1"]["id"], "failed", reason="user")
        ready = self._create_card("ready", feature_id=fid)
        store.move_card(ready["id"], "done", reason="user")
        store.move_card(ready["id"], "todo", reason="user")
        store.move_card(cards["blocked"]["id"], "todo", reason="user")
        store.move_card(cards["dep"]["id"], "todo", reason="user")
        store.add_link(cards["blocked"]["id"], cards["dep"]["id"],
                       "depends_on")
        status, body = _request(
            self.base + "/api/board/features/%s" % fid)
        self.assertEqual(status, 200)
        self.assertEqual([c["title"] for c in body["cards"]],
                         ["running", "ready", "dep", "blocked",
                          "done1", "failed1", "lonely"])
        self.assertEqual(
            [(c["title"], c["blocked"]) for c in body["cards"]],
            [("running", False), ("ready", False), ("dep", False),
             ("blocked", True), ("done1", False), ("failed1", False),
             ("lonely", False)])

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
