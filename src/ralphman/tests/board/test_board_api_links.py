#!/usr/bin/env python3
"""Card link endpoint tests for the board API (``board_api/tags.py``
``card_links`` route body).

Split out of the former ``test_board_api.py`` (goal: split by route
group, mirroring the ``ralphman/board_api/`` package layout). The shared
HTTP harness lives in ``board_api_helpers.py``.

Run with:  python -m unittest ralphman.tests.board.test_board_api_links -v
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


class BoardApiLinksTest(BoardApiTestCase):

    def test_card_links_happy_path(self):
        card = self._create_card("Main")
        other = self._create_card("Other")
        store = paths.get_board_store()
        store.add_link(card["id"], other["id"], "depends_on")
        self._move(other["id"], column="todo")
        status, body = _request(
            self.base + "/api/board/cards/%s/links" % card["id"])
        self.assertEqual(status, 200)
        links = body["links"]
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0]["kind"], "depends_on")
        self.assertEqual(links[0]["direction"], "out")
        # The linked card resolves to {id, title, column}.
        self.assertEqual(links[0]["card"],
                         {"id": other["id"], "title": "Other",
                          "column": "todo"})

    def test_card_links_degrades_to_bare_id_when_target_deleted(self):
        card = self._create_card("Main")
        other = self._create_card("Other")
        store = paths.get_board_store()
        store.add_link(card["id"], other["id"], "related_to")
        # Simulate a deleted target: ``delete_card`` cascades link rows
        # away, but ``links_for_card`` documents that link rows may
        # outlive cards, so the endpoint must degrade gracefully.
        with store._board() as conn:
            conn.execute("DELETE FROM cards WHERE id = ?", (other["id"],))
            conn.commit()
        status, body = _request(
            self.base + "/api/board/cards/%s/links" % card["id"])
        self.assertEqual(status, 200)
        links = body["links"]
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0]["card"], other["id"])

    def test_card_links_unknown_card_is_404(self):
        status, _ = _request(
            self.base + "/api/board/cards/%s/links" % UNKNOWN_ID)
        self.assertEqual(status, 404)


if __name__ == "__main__":
    unittest.main()
