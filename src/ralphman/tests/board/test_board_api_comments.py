#!/usr/bin/env python3
"""Card comment endpoint tests for the board API (``board_api/tags.py``
route bodies): comment reads and the add endpoint.

Split out of the former ``test_board_api.py`` (goal: split by route
group, mirroring the ``ralphman/board_api/`` package layout). The shared
HTTP harness lives in ``board_api_helpers.py``.

Run with:  python -m unittest ralphman.tests.board.test_board_api_comments -v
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


class BoardApiCommentsTest(BoardApiTestCase):

    def test_card_comments_happy_path(self):
        card = self._create_card()
        store = paths.get_board_store()
        store.add_comment(card["id"], "user", "first")
        store.add_comment(card["id"], "assistant", "second")
        status, body = _request(
            self.base + "/api/board/cards/%s/comments" % card["id"])
        self.assertEqual(status, 200)
        comments = body["comments"]
        self.assertEqual([c["text"] for c in comments], ["first", "second"])
        self.assertEqual([c["author"] for c in comments],
                         ["user", "assistant"])
        self.assertEqual([c["card_id"] for c in comments],
                         [card["id"]] * 2)
        # The send-to-loop flag is part of the listing (default on).
        self.assertEqual([c["send_to_loop"] for c in comments], [1, 1])

    def test_card_comments_empty(self):
        card = self._create_card()
        status, body = _request(
            self.base + "/api/board/cards/%s/comments" % card["id"])
        self.assertEqual(status, 200)
        self.assertEqual(body["comments"], [])

    # -- POST /api/board/cards/<id>/comments ---------------------------------

    def test_post_comment_happy_path(self):
        card = self._create_card()
        status, body = _request(
            self.base + "/api/board/cards/%s/comments" % card["id"], "POST",
            {"text": "looks good", "author": "alice"})
        self.assertEqual(status, 201)
        self.assertEqual(body["card_id"], card["id"])
        self.assertEqual(body["text"], "looks good")
        self.assertEqual(body["author"], "alice")
        # The comment shows up in the comments endpoint.
        status, body = _request(
            self.base + "/api/board/cards/%s/comments" % card["id"])
        self.assertEqual(status, 200)
        self.assertEqual([c["text"] for c in body["comments"]],
                         ["looks good"])

    def test_post_comment_default_author(self):
        card = self._create_card()
        status, body = _request(
            self.base + "/api/board/cards/%s/comments" % card["id"], "POST",
            {"text": "hi"})
        self.assertEqual(status, 201)
        self.assertEqual(body["author"], "user")

    def test_post_comment_empty_text_is_400(self):
        card = self._create_card()
        status, body = _request(
            self.base + "/api/board/cards/%s/comments" % card["id"], "POST",
            {"text": "   "})
        self.assertEqual(status, 400)
        self.assertIn("empty", body["error"])
        status, _ = _request(
            self.base + "/api/board/cards/%s/comments" % card["id"], "POST",
            {})
        self.assertEqual(status, 400)

    def test_post_comment_unknown_card_is_404(self):
        status, _ = _request(
            self.base + "/api/board/cards/%s/comments" % UNKNOWN_ID, "POST",
            {"text": "hi"})
        self.assertEqual(status, 404)

    def test_post_comment_publishes_board_event(self):
        card = self._create_card()
        status, body = _request(
            self.base + "/api/board/cards/%s/comments" % card["id"], "POST",
            {"text": "note"})
        self.assertEqual(status, 201)
        rows = events_log.read_events("test", after_seq=0,
                                      channel="board")
        comment_events = [r for r in rows
                          if r["payload"].get("cardId") == card["id"]
                          and "comment" in r["payload"]]
        self.assertEqual(len(comment_events), 1)
        payload = comment_events[0]["payload"]
        self.assertEqual(payload["cardId"], card["id"])
        self.assertEqual(payload["comment"]["id"], body["id"])
        self.assertEqual(payload["comment"]["text"], "note")

    # -- POST /api/board/cards/<id>/comments/<cid>/send-to-loop --------------

    def _toggle(self, card_id, comment_id, send):
        return _request(
            self.base + "/api/board/cards/%s/comments/%s/send-to-loop"
            % (card_id, comment_id), "POST", {"send": send})

    def test_send_to_loop_toggle_happy_path(self):
        card = self._create_card()
        store = paths.get_board_store()
        comment = store.add_comment(card["id"], "user", "note")
        status, body = self._toggle(card["id"], comment["id"], False)
        self.assertEqual(status, 200)
        self.assertEqual(body["send_to_loop"], 0)
        self.assertEqual(body["text"], "note")  # text untouched
        # The listing reflects the flip.
        status, body = _request(
            self.base + "/api/board/cards/%s/comments" % card["id"])
        self.assertEqual(status, 200)
        self.assertEqual(body["comments"][0]["send_to_loop"], 0)
        # And flipping back on works.
        status, body = self._toggle(card["id"], comment["id"], True)
        self.assertEqual(status, 200)
        self.assertEqual(body["send_to_loop"], 1)

    def test_send_to_loop_unknown_card_is_404(self):
        status, _ = self._toggle(UNKNOWN_ID, 1, False)
        self.assertEqual(status, 404)

    def test_send_to_loop_unknown_comment_is_404(self):
        card = self._create_card()
        status, body = self._toggle(card["id"], 999999, False)
        self.assertEqual(status, 404)
        self.assertIn("Comment not found", body["error"])

    def test_send_to_loop_comment_of_other_card_is_404(self):
        a = self._create_card()
        b = self._create_card()
        comment = paths.get_board_store().add_comment(b["id"], "user", "n")
        status, _ = self._toggle(a["id"], comment["id"], False)
        self.assertEqual(status, 404)

    def test_send_to_loop_non_boolean_send_is_400(self):
        card = self._create_card()
        comment = paths.get_board_store().add_comment(card["id"], "user", "n")
        status, _ = self._toggle(card["id"], comment["id"], "yes")
        self.assertEqual(status, 400)

    def test_send_to_loop_publishes_board_event(self):
        card = self._create_card()
        comment = paths.get_board_store().add_comment(card["id"], "user", "n")
        status, _ = self._toggle(card["id"], comment["id"], False)
        self.assertEqual(status, 200)
        rows = events_log.read_events("test", after_seq=0, channel="board")
        updated = [r for r in rows
                   if r["payload"].get("type") == "card_comment_updated"
                   or r["payload"].get("comment", {}).get("id")
                   == comment["id"]]
        # Filter to the update event specifically (the add event also
        # carries a comment payload).
        updated = [r for r in updated
                   if r["payload"].get("comment", {}).get("send_to_loop")
                   == 0]
        self.assertEqual(len(updated), 1)
        self.assertEqual(updated[0]["payload"]["cardId"], card["id"])


if __name__ == "__main__":
    unittest.main()
