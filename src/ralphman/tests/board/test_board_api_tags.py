#!/usr/bin/env python3
"""Card tag endpoint tests for the board API (``board_api/tags.py``
route bodies): tag reads and the add/remove endpoint.

Split out of the former ``test_board_api.py`` (goal: split by route
group, mirroring the ``ralphman/board_api/`` package layout). The shared
HTTP harness lives in ``board_api_helpers.py``.

Run with:  python -m unittest ralphman.tests.board.test_board_api_tags -v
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
)

# ``board_api_helpers`` puts the ralphman package on sys.path; import
# the runtime modules after it so the plain-name imports resolve.
import ralphman.paths  # noqa: E402
paths = ralphman.paths  # noqa: F811
import ralphman.events_log  # noqa: E402
events_log = ralphman.events_log  # noqa: F811


class BoardApiTagsTest(BoardApiTestCase):

    def test_card_tags_happy_path(self):
        card = self._create_card()
        store = paths.get_board_store()
        store.add_tags(card["id"], ["bug", "alpha"])
        status, body = _request(
            self.base + "/api/board/cards/%s/tags" % card["id"])
        self.assertEqual(status, 200)
        self.assertEqual(body["tags"], ["alpha", "bug"])

    def test_card_tags_empty(self):
        card = self._create_card()
        status, body = _request(
            self.base + "/api/board/cards/%s/tags" % card["id"])
        self.assertEqual(status, 200)
        self.assertEqual(body["tags"], [])

    def test_card_tags_unknown_card_is_404(self):
        status, _ = _request(
            self.base + "/api/board/cards/%s/tags" % UNKNOWN_ID)
        self.assertEqual(status, 404)

    # -- POST /api/board/cards/<id>/tags -------------------------------------

    def test_post_tags_add(self):
        card = self._create_card()
        status, body = _request(
            self.base + "/api/board/cards/%s/tags" % card["id"], "POST",
            {"add": ["bug", "alpha"]})
        self.assertEqual(status, 200)
        self.assertEqual(body["cardId"], card["id"])
        self.assertEqual(body["tags"], ["alpha", "bug"])
        # The GET endpoint reflects the same state.
        status, body = _request(
            self.base + "/api/board/cards/%s/tags" % card["id"])
        self.assertEqual(body["tags"], ["alpha", "bug"])

    def test_post_tags_remove(self):
        card = self._create_card()
        store = paths.get_board_store()
        store.add_tags(card["id"], ["bug", "alpha"])
        status, body = _request(
            self.base + "/api/board/cards/%s/tags" % card["id"], "POST",
            {"remove": ["bug"]})
        self.assertEqual(status, 200)
        self.assertEqual(body["tags"], ["alpha"])

    def test_post_tags_add_and_remove_together(self):
        card = self._create_card()
        store = paths.get_board_store()
        store.add_tags(card["id"], ["bug"])
        status, body = _request(
            self.base + "/api/board/cards/%s/tags" % card["id"], "POST",
            {"add": ["urgent"], "remove": ["bug"]})
        self.assertEqual(status, 200)
        self.assertEqual(body["tags"], ["urgent"])

    def test_post_tags_normalises_names(self):
        card = self._create_card()
        status, body = _request(
            self.base + "/api/board/cards/%s/tags" % card["id"], "POST",
            {"add": ["  Bug  ", "URGENT"]})
        self.assertEqual(status, 200)
        self.assertEqual(body["tags"], ["bug", "urgent"])
        # Removal normalises the same way.
        status, body = _request(
            self.base + "/api/board/cards/%s/tags" % card["id"], "POST",
            {"remove": ["BUG"]})
        self.assertEqual(status, 200)
        self.assertEqual(body["tags"], ["urgent"])

    def test_post_tags_requires_add_or_remove(self):
        card = self._create_card()
        status, body = _request(
            self.base + "/api/board/cards/%s/tags" % card["id"], "POST", {})
        self.assertEqual(status, 400)
        self.assertIn("add", body["error"])

    def test_post_tags_bad_payload_is_400(self):
        card = self._create_card()
        status, _ = _request(
            self.base + "/api/board/cards/%s/tags" % card["id"], "POST",
            {"add": "not-a-list"})
        self.assertEqual(status, 400)
        status, _ = _request(
            self.base + "/api/board/cards/%s/tags" % card["id"], "POST",
            {"add": [1, 2]})
        self.assertEqual(status, 400)

    def test_post_tags_unknown_card_is_404(self):
        status, _ = _request(
            self.base + "/api/board/cards/%s/tags" % UNKNOWN_ID, "POST",
            {"add": ["bug"]})
        self.assertEqual(status, 404)

    def test_post_tags_publishes_board_event(self):
        card = self._create_card()
        status, body = _request(
            self.base + "/api/board/cards/%s/tags" % card["id"], "POST",
            {"add": ["bug"]})
        self.assertEqual(status, 200)
        rows = events_log.read_events("test", after_seq=0,
                                      channel="board")
        tag_events = [r for r in rows
                      if r["payload"].get("cardId") == card["id"]
                      and "tags" in r["payload"]]
        self.assertEqual(len(tag_events), 1)
        self.assertEqual(tag_events[0]["payload"]["cardId"], card["id"])
        self.assertEqual(tag_events[0]["payload"]["tags"], ["bug"])


if __name__ == "__main__":
    unittest.main()
