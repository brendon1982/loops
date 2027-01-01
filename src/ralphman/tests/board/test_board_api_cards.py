#!/usr/bin/env python3
"""Card CRUD, movement, stop, and board-snapshot tests for the board API
endpoints in ralphman/server.py (``board_api/cards.py`` route bodies).

Split out of the former ``test_board_api.py`` (goal: split by route
group, mirroring the ``ralphman/board_api/`` package layout). The shared
HTTP harness lives in ``board_api_helpers.py``.

Run with:  python -m unittest ralphman.tests.board.test_board_api_cards -v
"""

import os
import unittest

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# The tree root hosts the shared helper modules; the per-file
# discover run only puts this subfolder on sys.path.
from board_api_helpers import (  # noqa: F401
    BoardApiTestCase,
    UNKNOWN_ID,
    _request,
)


class BoardApiCardsTest(BoardApiTestCase):

    # -- GET /api/board ----------------------------------------------------

    def test_board_snapshot_empty(self):
        status, body = _request(self.base + "/api/board")
        self.assertEqual(status, 200)
        self.assertEqual(set(body["columns"]),
                         {"backlog", "todo", "wip", "done", "failed"})
        for cards in body["columns"].values():
            self.assertEqual(cards, [])

    def test_board_snapshot_groups_and_orders_by_position(self):
        a = self._create_card("A")
        b = self._create_card("B")
        self._move(a["id"], column="todo")
        self._move(b["id"], column="todo", position=0.1)
        status, body = _request(self.base + "/api/board")
        self.assertEqual(status, 200)
        todo = body["columns"]["todo"]
        self.assertEqual([c["id"] for c in todo], [b["id"], a["id"]])
        self.assertEqual([c["id"] for c in body["columns"]["backlog"]], [])

    # -- POST /api/board/cards ---------------------------------------------

    def test_create_card_happy_path(self):
        card = self._create_card("Fix the bug", "details here",
                                 "Goal title line\nGoal body line")
        self.assertEqual(card["title"], "Fix the bug")
        self.assertEqual(card["description"], "details here")
        self.assertEqual(card["column"], "backlog")
        self.assertTrue(os.path.isfile(card["goal_db"]))
        # A create history row exists.
        status, body = _request(
            self.base + "/api/board/cards/%s/history" % card["id"])
        self.assertEqual(status, 200)
        self.assertEqual(len(body["history"]), 1)
        self.assertEqual(body["history"][0]["reason"], "create")
        self.assertIsNone(body["history"][0]["from_column"])
        self.assertEqual(body["history"][0]["to_column"], "backlog")

    def test_create_card_publishes_exactly_one_durable_event(self):
        # The store is the single publisher: the HTTP create path must
        # emit exactly one card_created row (no duplicate publish).
        import ralphman.events_log as events_log
        card = self._create_card("Only once")
        rows = [row for row in events_log.read_events(
            "create-event-test", channel="board")
            if row["type"] == "card_created"]
        self.assertEqual(len(rows), 1)
        payload = rows[0]["payload"]
        self.assertEqual(payload["type"], "card_created")
        self.assertEqual(payload["card"]["id"], card["id"])
        self.assertNotIn("chatId", payload)

    def test_create_card_empty_title_is_400(self):
        status, body = _request(self.base + "/api/board/cards", "POST",
                                {"title": "   "})
        self.assertEqual(status, 400)
        self.assertIn("title", body["error"].lower())

    def test_create_card_non_string_fields_are_400(self):
        for field in ("title", "description", "goal"):
            status, _ = _request(self.base + "/api/board/cards", "POST",
                                 {field: 42})
            self.assertEqual(status, 400, field)

    def test_create_card_missing_feature_id_is_400(self):
        # feature_id is required: every goal card has a feature parent.
        status, body = _request(self.base + "/api/board/cards", "POST",
                                {"title": "Orphan"})
        self.assertEqual(status, 400)
        self.assertIn("feature", body["error"].lower())

    def test_create_card_blank_feature_id_is_400(self):
        status, body = _request(self.base + "/api/board/cards", "POST",
                                {"title": "Orphan", "feature_id": "  "})
        self.assertEqual(status, 400)
        self.assertIn("feature", body["error"].lower())

    def test_create_card_unknown_feature_id_is_404(self):
        status, body = _request(self.base + "/api/board/cards", "POST",
                                {"title": "Orphan", "feature_id": UNKNOWN_ID})
        self.assertEqual(status, 404)
        self.assertIn("feature", body["error"].lower())

    def test_create_card_with_feature_id(self):
        feature = self._create_feature()
        card = self._create_card("Goal", feature_id=feature["id"])
        self.assertEqual(card["feature_id"], feature["id"])

    def test_create_card_non_string_feature_id_is_400(self):
        status, _ = _request(self.base + "/api/board/cards", "POST",
                             {"title": "C", "feature_id": 42})
        self.assertEqual(status, 400)

    # -- GET /api/board/cards/<id> -----------------------------------------

    def test_get_card_returns_metadata_and_goal_text(self):
        card = self._create_card("T", "D", "First line\nSecond line")
        status, body = _request(self.base + "/api/board/cards/%s" % card["id"])
        self.assertEqual(status, 200)
        self.assertEqual(body["id"], card["id"])
        self.assertEqual(body["title"], "T")
        self.assertEqual(body["description"], "D")
        # The goal row's title follows the card title; the goal text is
        # the body, stored verbatim.
        self.assertEqual(body["goal"]["title"], "T")
        self.assertEqual(body["goal"]["body"], "First line\nSecond line")

    def test_get_card_unknown_id_is_404(self):
        status, _ = _request(self.base + "/api/board/cards/%s" % UNKNOWN_ID)
        self.assertEqual(status, 404)

    def test_get_card_malformed_id_is_404(self):
        status, _ = _request(self.base + "/api/board/cards/not-an-id")
        self.assertEqual(status, 404)

    def test_get_card_unknown_subpath_is_404(self):
        card = self._create_card()
        status, _ = _request(
            self.base + "/api/board/cards/%s/bogus" % card["id"])
        self.assertEqual(status, 404)

    # -- PUT /api/board/cards/<id> -----------------------------------------

    def test_update_card_backlog_only(self):
        card = self._create_card("Old", "old desc", "old goal")
        status, body = _request(
            self.base + "/api/board/cards/%s" % card["id"], "PUT",
            {"title": "New", "description": "new desc",
             "goal": "New goal body"})
        self.assertEqual(status, 200)
        self.assertEqual(body["title"], "New")
        self.assertEqual(body["description"], "new desc")
        # The goal text is the body alone: stored verbatim,
        # the title comes from the Title input.
        self.assertEqual(body["goal"]["title"], "New")
        self.assertEqual(body["goal"]["body"], "New goal body")

    def test_update_non_backlog_card_is_409(self):
        card = self._create_card()
        self._move(card["id"], column="todo")
        status, body = _request(
            self.base + "/api/board/cards/%s" % card["id"], "PUT",
            {"title": "Nope"})
        self.assertEqual(status, 409)
        self.assertIn("backlog", body["error"])

    def test_update_unknown_card_is_404(self):
        status, _ = _request(self.base + "/api/board/cards/%s" % UNKNOWN_ID,
                             "PUT", {"title": "Nope"})
        self.assertEqual(status, 404)

    def test_update_non_string_field_is_400(self):
        card = self._create_card()
        status, _ = _request(self.base + "/api/board/cards/%s" % card["id"],
                             "PUT", {"title": 42})
        self.assertEqual(status, 400)

    # -- DELETE /api/board/cards/<id> --------------------------------------

    def test_delete_card_removes_card_and_goal_db(self):
        card = self._create_card()
        goal_db = card["goal_db"]
        status, body = _request(
            self.base + "/api/board/cards/%s" % card["id"], "DELETE")
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertFalse(os.path.isfile(goal_db))
        status, _ = _request(self.base + "/api/board/cards/%s" % card["id"])
        self.assertEqual(status, 404)

    def test_delete_wip_card_without_running_loop_succeeds(self):
        # A wip card with no loop for it (no scheduler, or the scheduler
        # is not on this card) deletes normally.
        from tools.feature_board.goal_stop_support import MSG_DELETE_RUNNING_LOOP
        card = self._create_card()
        self._move(card["id"], column="todo")
        self._move(card["id"], column="wip")
        status, body = _request(
            self.base + "/api/board/cards/%s" % card["id"], "DELETE")
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertNotIn(MSG_DELETE_RUNNING_LOOP, body.get("error", ""))

    def test_delete_running_loop_card_is_409(self):
        import ralphman.paths as paths  # noqa: F401  (re-exported by board_api_helpers)
        card = self._create_card()
        self._move(card["id"], column="todo")
        try:
            self._start_fake_scheduler()
            # The scheduler moved the card into wip and is running its
            # loop on it; deleting now would take its goal DB away.
            self._move(card["id"], column="wip")
            status, body = _request(
                self.base + "/api/board/cards/%s" % card["id"], "DELETE")
            self.assertEqual(status, 409)
            self.assertIn("goal_stop", body["error"])
            # Zero delete side effects: the card is still on the board.
            status, body = _request(self.base + "/api/board/cards/%s" %
                                    card["id"])
            self.assertEqual(status, 200)
        finally:
            paths.scheduler.stop()
            paths.scheduler = None

    def test_delete_wrong_current_card_is_not_blocked(self):
        # The running loop belongs to another card: deleting this wip
        # card does not touch the running loop, so it proceeds.
        import ralphman.paths as paths  # noqa: F401  (re-exported by board_api_helpers)
        doomed = self._create_card("Doomed")
        other = self._create_card("Other")
        self._move(doomed["id"], column="todo")
        self._move(doomed["id"], column="wip")
        self._move(other["id"], column="todo")
        try:
            self._start_fake_scheduler()
            status, body = _request(
                self.base + "/api/board/cards/%s" % doomed["id"], "DELETE")
            self.assertEqual(status, 200)
            self.assertTrue(body["ok"])
        finally:
            paths.scheduler.stop()
            paths.scheduler = None

    def test_delete_unknown_card_is_404(self):
        status, _ = _request(self.base + "/api/board/cards/%s" % UNKNOWN_ID,
                             "DELETE")
        self.assertEqual(status, 404)

    # -- POST /api/board/cards/<id>/move -----------------------------------

    def test_move_card_cross_column_writes_history(self):
        card = self._create_card()
        status, body = self._move(card["id"], column="todo")
        self.assertEqual(status, 200)
        self.assertEqual(body["column"], "todo")
        status, body = _request(
            self.base + "/api/board/cards/%s/history" % card["id"])
        self.assertEqual(status, 200)
        moves = [h for h in body["history"] if h["reason"] == "agent"]
        self.assertEqual(len(moves), 1)
        self.assertEqual(moves[0]["from_column"], "backlog")
        self.assertEqual(moves[0]["to_column"], "todo")

    def test_move_card_same_column_position_reorders_without_history(self):
        a = self._create_card("A")
        b = self._create_card("B")
        before = _request(self.base + "/api/board/cards/%s/history" % a["id"])
        self.assertEqual(before[0], 200)
        status, body = self._move(a["id"], position=100.0)
        self.assertEqual(status, 200)
        self.assertEqual(body["column"], "backlog")
        self.assertGreater(body["position"], b["position"])
        after = _request(self.base + "/api/board/cards/%s/history" % a["id"])
        self.assertEqual(after[1], before[1])  # no new history row

    def test_move_wip_card_is_409(self):
        card = self._create_card()
        self._move(card["id"], column="wip")
        status, body = self._move(card["id"], column="done")
        self.assertEqual(status, 409)
        self.assertIn("wip", body["error"])

    def test_move_invalid_column_is_400(self):
        card = self._create_card()
        status, _ = self._move(card["id"], column="nowhere")
        self.assertEqual(status, 400)

    def test_move_unknown_card_is_404(self):
        status, _ = self._move(UNKNOWN_ID, column="todo")
        self.assertEqual(status, 404)

    def test_move_non_string_column_is_400(self):
        card = self._create_card()
        status, _ = _request(
            self.base + "/api/board/cards/%s/move" % card["id"], "POST",
            {"column": 42})
        self.assertEqual(status, 400)

    # -- POST /api/board/cards/<id>/stop -----------------------------------

    def test_stop_non_wip_card_is_409(self):
        card = self._create_card()
        status, body = _request(
            self.base + "/api/board/cards/%s/stop" % card["id"], "POST")
        self.assertEqual(status, 409)
        self.assertFalse(body["ok"])

    def test_stop_without_scheduler_is_409(self):
        card = self._create_card()
        self._move(card["id"], column="wip")
        status, body = _request(
            self.base + "/api/board/cards/%s/stop" % card["id"], "POST")
        self.assertEqual(status, 409)
        self.assertFalse(body["ok"])

    def test_stop_running_loop_is_200(self):
        import ralphman.paths as paths  # noqa: F401  (re-exported by board_api_helpers)
        card = self._create_card()
        self._move(card["id"], column="todo")
        try:
            self._start_fake_scheduler()
            status, body = _request(
                self.base + "/api/board/cards/%s/stop" % card["id"], "POST")
            self.assertEqual(status, 200)
            self.assertTrue(body["ok"])
        finally:
            paths.scheduler.stop()
            paths.scheduler = None

    def test_stop_wrong_card_is_409(self):
        import ralphman.paths as paths  # noqa: F401  (re-exported by board_api_helpers)
        card = self._create_card()
        other = self._create_card()
        self._move(card["id"], column="todo")
        try:
            self._start_fake_scheduler()
            status, body = _request(
                self.base + "/api/board/cards/%s/stop" % other["id"], "POST")
            self.assertEqual(status, 409)
            self.assertFalse(body["ok"])
        finally:
            paths.scheduler.stop()
            paths.scheduler = None

    def test_stop_unknown_card_is_404(self):
        status, _ = _request(
            self.base + "/api/board/cards/%s/stop" % UNKNOWN_ID, "POST")
        self.assertEqual(status, 404)

    # -- POST /api/board/cards/<id>/force-progress --------------------------

    def test_force_progress_non_wip_card_is_409(self):
        card = self._create_card()
        status, body = _request(
            self.base + "/api/board/cards/%s/force-progress" % card["id"],
            "POST")
        self.assertEqual(status, 409)
        self.assertFalse(body["ok"])

    def test_force_progress_without_scheduler_is_409(self):
        card = self._create_card()
        self._move(card["id"], column="wip")
        status, body = _request(
            self.base + "/api/board/cards/%s/force-progress" % card["id"],
            "POST")
        self.assertEqual(status, 409)
        self.assertFalse(body["ok"])
        self.assertIn("Scheduler is not running", body["message"])

    def test_force_progress_running_loop_is_200(self):
        import ralphman.paths as paths  # noqa: F401  (re-exported by board_api_helpers)
        card = self._create_card()
        self._move(card["id"], column="todo")
        try:
            signals = self._start_fake_scheduler(observe_force=True)
            status, body = _request(
                self.base + "/api/board/cards/%s/force-progress" % card["id"],
                "POST")
            self.assertEqual(status, 200, body)
            self.assertTrue(body["ok"])
            # The running loop's per-run signal was set and its cancel
            # event left alone: forcing progress is not a stop.
            self.assertTrue(signals["force_progress"].is_set())
            self.assertFalse(signals["cancel"].is_set())
            self.assertTrue(paths.scheduler.is_running)
        finally:
            paths.scheduler.stop()
            paths.scheduler = None

    def test_force_progress_wrong_card_is_409(self):
        import ralphman.paths as paths  # noqa: F401  (re-exported by board_api_helpers)
        card = self._create_card()
        other = self._create_card()
        self._move(card["id"], column="todo")
        try:
            signals = self._start_fake_scheduler(observe_force=True)
            status, body = _request(
                self.base + "/api/board/cards/%s/force-progress"
                % other["id"], "POST")
            self.assertEqual(status, 409)
            self.assertFalse(body["ok"])
            # The running loop was not signalled at all.
            self.assertFalse(signals["force_progress"].is_set())
        finally:
            paths.scheduler.stop()
            paths.scheduler = None

    def test_force_progress_unknown_card_is_404(self):
        status, _ = _request(
            self.base + "/api/board/cards/%s/force-progress" % UNKNOWN_ID,
            "POST")
        self.assertEqual(status, 404)

    def test_force_progress_publishes_durable_board_event(self):
        import ralphman.paths as paths  # noqa: F401  (re-exported by board_api_helpers)
        card = self._create_card()
        self._move(card["id"], column="todo")
        try:
            self._start_fake_scheduler(observe_force=True)
            status, _ = _request(
                self.base + "/api/board/cards/%s/force-progress"
                % card["id"], "POST")
            self.assertEqual(status, 200)
            rows = self._board_rows("card_force_progress_requested")
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["payload"]["cardId"], card["id"])
        finally:
            paths.scheduler.stop()
            paths.scheduler = None

    def test_refused_force_progress_publishes_no_event(self):
        card = self._create_card()
        status, _ = _request(
            self.base + "/api/board/cards/%s/force-progress" % card["id"],
            "POST")
        self.assertEqual(status, 409)
        self.assertEqual(self._board_rows("card_force_progress_requested"),
                         [])


if __name__ == "__main__":
    unittest.main()
