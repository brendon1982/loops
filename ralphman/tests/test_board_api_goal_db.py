#!/usr/bin/env python3
"""Goal-DB read endpoint tests for the board API (``board_api/goal_db.py``
route bodies): card events paging, iterations, and the progress field on
``GET /api/board/cards/<id>``.

Split out of the former ``test_board_api.py`` (goal: split by route
group, mirroring the ``ralphman/board_api/`` package layout). The shared
HTTP harness lives in ``board_api_helpers.py``.

Run with:  python -m unittest ralphman.tests.test_board_api_goal_db -v
"""

import unittest

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from board_api_helpers import (  # noqa: F401
    BoardApiTestCase,
    UNKNOWN_ID,
    _request,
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
        iterations = body["iterations"]
        self.assertEqual([i["number"] for i in iterations], [1, 2])
        self.assertEqual(iterations[0]["status"], "complete")
        self.assertEqual(iterations[0]["started"], 100.0)
        self.assertEqual(iterations[0]["finished"], 101.0)
        self.assertEqual(iterations[0]["steps"], 3)
        # tokens is currently always NULL (the engine never passes it).
        self.assertIsNone(iterations[0]["tokens"])
        self.assertIsNone(iterations[1]["finished"])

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
