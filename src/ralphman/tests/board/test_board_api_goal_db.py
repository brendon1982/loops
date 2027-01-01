#!/usr/bin/env python3
"""Goal-DB read endpoint tests for the board API (``board_api/goal_db.py``
route bodies): card events paging, iterations, and the progress field on
``GET /api/board/cards/<id>``.

Split out of the former ``test_board_api.py`` (goal: split by route
group, mirroring the ``ralphman/board_api/`` package layout). The shared
HTTP harness lives in ``board_api_helpers.py``.

Run with:  python -m unittest ralphman.tests.board.test_board_api_goal_db -v
"""

import unittest

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# The tree root hosts the shared helper modules; the per-file
# discover run only puts this subfolder on sys.path.
from board_api_helpers import (  # noqa: F401
    BoardApiTestCase,
    UNKNOWN_ID,
    _request,
    inspect_connect,
)


class BoardApiGoalDbTest(BoardApiTestCase):

    # -- GET /api/board/cards/<id>/events ----------------------------------

    def test_card_events_paging(self):
        card = self._create_card()
        self._write_goal_events(card, [
            (1, "iteration", 0, {"a": 1}),
            (1, "step", 1, {"b": 2}),
            (2, "step", 2, {"c": 3}),
        ])
        status, body = _request(
            self.base + "/api/board/cards/%s/events?limit=2" % card["id"])
        self.assertEqual(status, 200)
        self.assertEqual(body["cardId"], card["id"])
        self.assertEqual(body["afterSeq"], 0)
        self.assertEqual(len(body["events"]), 2)
        self.assertEqual([e["seq"] for e in body["events"]], [1, 2])
        self.assertEqual(body["events"][0]["payload"], {"a": 1})
        last_seq = body["lastSeq"]
        status, body = _request(
            self.base + "/api/board/cards/%s/events?after_seq=%d"
            % (card["id"], last_seq))
        self.assertEqual(status, 200)
        self.assertEqual(len(body["events"]), 1)
        self.assertEqual(body["events"][0]["seq"], last_seq + 1)

    def test_card_events_unknown_card_is_404(self):
        status, _ = _request(
            self.base + "/api/board/cards/%s/events" % UNKNOWN_ID)
        self.assertEqual(status, 404)

    def test_card_events_negative_params_are_400(self):
        card = self._create_card()
        status, _ = _request(
            self.base + "/api/board/cards/%s/events?after_seq=-1" % card["id"])
        self.assertEqual(status, 400)

    # -- goal-detail read endpoints -----------------------------------------

    def test_card_iterations_happy_path(self):
        card = self._create_card()
        self._write_iterations(card, [
            (1, "complete", 100.0, 101.0, 3, None),
            (2, "running", 102.0, None, None, None),
        ])
        status, body = _request(
            self.base + "/api/board/cards/%s/iterations" % card["id"])
        self.assertEqual(status, 200)
        groups = body["iterations"]
        self.assertEqual(len(groups), 1)
        self.assertIsNone(groups[0]["run_id"])
        self.assertIsNone(groups[0]["first_event"])
        iterations = groups[0]["iterations"]
        self.assertEqual([i["number"] for i in iterations], [1, 2])
        self.assertEqual(iterations[0]["status"], "complete")
        self.assertEqual(iterations[0]["started"], 100.0)
        self.assertEqual(iterations[0]["finished"], 101.0)
        self.assertEqual(iterations[0]["steps"], 3)
        # tokens is currently always NULL (the engine never passes it).
        self.assertIsNone(iterations[0]["tokens"])
        self.assertIsNone(iterations[1]["finished"])

    def test_card_iterations_groups_by_run(self):
        card = self._create_card()
        self._write_run_iterations(card, "run-a", [
            (1, "complete", 100.0, 101.0, 3, None),
            (2, "failed", 102.0, 103.0, 5, None),
        ])
        self._write_run_iterations(card, "run-b", [
            (1, "running", 200.0, None, None, None),
        ])
        self._write_goal_events(
            card, [(1, "note", None, {"text": "a"}),
                   (2, "note", None, {"text": "b"})], run_id="run-a")
        self._write_goal_events(
            card, [(1, "note", None, {"text": "c"})], run_id="run-b")
        # Stamp distinct created timestamps so first_event ordering is
        # deterministic: the helper uses time.time(); overwrite created.
        conn = inspect_connect(card["goal_db"])
        try:
            conn.execute("UPDATE events SET created = 50.0 "
                         "WHERE run_id = 'run-a'")
            conn.execute("UPDATE events SET created = 300.0 "
                         "WHERE run_id = 'run-b'")
            conn.commit()
        finally:
            conn.close()
        status, body = _request(
            self.base + "/api/board/cards/%s/iterations" % card["id"])
        self.assertEqual(status, 200)
        groups = body["iterations"]
        self.assertEqual([g["run_id"] for g in groups], ["run-a", "run-b"])
        self.assertEqual(groups[0]["first_event"], 50.0)
        self.assertEqual(groups[1]["first_event"], 300.0)
        self.assertEqual([i["number"] for i in groups[0]["iterations"]],
                         [1, 2])
        self.assertEqual([i["status"] for i in groups[0]["iterations"]],
                         ["complete", "failed"])
        self.assertEqual([i["number"] for i in groups[1]["iterations"]], [1])

    def test_card_iterations_legacy_group_sorts_first(self):
        card = self._create_card()
        self._write_iterations(card, [
            (1, "complete", 100.0, 101.0, 3, None),
        ])
        self._write_run_iterations(card, "run-a", [
            (1, "complete", 200.0, 201.0, 2, None),
        ])
        status, body = _request(
            self.base + "/api/board/cards/%s/iterations" % card["id"])
        self.assertEqual(status, 200)
        groups = body["iterations"]
        self.assertEqual([g["run_id"] for g in groups], [None, "run-a"])

    def test_card_iterations_run_with_no_events_has_null_first_event(self):
        card = self._create_card()
        self._write_run_iterations(card, "run-a", [
            (1, "complete", 100.0, 101.0, 3, None),
        ])
        status, body = _request(
            self.base + "/api/board/cards/%s/iterations" % card["id"])
        self.assertEqual(status, 200)
        groups = body["iterations"]
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]["run_id"], "run-a")
        self.assertIsNone(groups[0]["first_event"])

    def test_card_iterations_empty(self):
        card = self._create_card()
        status, body = _request(
            self.base + "/api/board/cards/%s/iterations" % card["id"])
        self.assertEqual(status, 200)
        self.assertEqual(body["iterations"], [])

    def test_card_iterations_unknown_card_is_404(self):
        status, _ = _request(
            self.base + "/api/board/cards/%s/iterations" % UNKNOWN_ID)
        self.assertEqual(status, 404)

    def test_get_card_includes_progress(self):
        card = self._create_card("T", "D", "First line\nSecond line")
        # No progress record yet: empty text, no timestamp.
        status, body = _request(
            self.base + "/api/board/cards/%s" % card["id"])
        self.assertEqual(status, 200)
        self.assertEqual(body["progress"], {"text": "", "updated": None})
        self._write_progress(card, "## Iteration 1\nDid some work.", 123.5)
        status, body = _request(
            self.base + "/api/board/cards/%s" % card["id"])
        self.assertEqual(status, 200)
        self.assertEqual(body["progress"]["text"],
                         "## Iteration 1\nDid some work.")
        self.assertEqual(body["progress"]["updated"], 123.5)
        # The goal payload is unchanged alongside the new field.
        self.assertEqual(body["goal"]["title"], "T")


if __name__ == "__main__":
    unittest.main()
