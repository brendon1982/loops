#!/usr/bin/env python3
"""Comment tests for the Kanban board storage abstraction
(ralphman/board package).

Split out of the former ``test_board.py`` (goal: split by feature).

Run with:  python -m unittest ralphman.tests.board.test_board_comments -v
"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "..", "migrations"))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from tools.support.test_db import inspect_connect  # noqa: E402

# Import the migrations package the same way board.py does, so both refer
# to the same module object (and the same schema registry). Importing the
# package also imports board_migrations, registering its schemas.
try:
    from ralphman import migrations
except ImportError:  # running with ralphman/ itself on sys.path
    import migrations

import board_migrations  # noqa: E402,F401  (registers the schemas)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from db_template import BoardTemplateMixin  # noqa: E402
from board import CardNotFoundError  # noqa: E402


def _fid(store):
    """Create a feature and return its id (every card needs a parent)."""
    return store.create_feature("Feature")["id"]



class BoardCommentsTest(BoardTemplateMixin, unittest.TestCase):
    # The shared harness (db_template.BoardTemplateMixin) builds one
    # pre-migrated template per class and copies it per test; setUp
    # provides self.tmpdir / self.board_path / self.store.

    def test_add_comment_records_the_annotation(self):
        card = self.store.create_card("Alpha", feature_id=_fid(self.store))
        comment = self.store.add_comment(card["id"], "user", "decided X")
        self.assertEqual(comment["card_id"], card["id"])
        self.assertEqual(comment["author"], "user")
        self.assertEqual(comment["text"], "decided X")
        self.assertIsInstance(comment["created"], float)
        self.assertGreater(comment["id"], 0)

    def test_add_comment_empty_author_defaults_to_assistant(self):
        card = self.store.create_card("Alpha", feature_id=_fid(self.store))
        comment = self.store.add_comment(card["id"], "", "note")
        self.assertEqual(comment["author"], "assistant")

    def test_add_comment_empty_text_raises(self):
        card = self.store.create_card("Alpha", feature_id=_fid(self.store))
        with self.assertRaises(ValueError):
            self.store.add_comment(card["id"], "user", "   ")

    def test_add_comment_unknown_card_raises(self):
        with self.assertRaises(CardNotFoundError):
            self.store.add_comment("nope", "user", "note")

    def test_comments_for_card_is_oldest_first(self):
        card = self.store.create_card("Alpha", feature_id=_fid(self.store))
        self.store.add_comment(card["id"], "user", "first")
        self.store.add_comment(card["id"], "assistant", "second")
        self.store.add_comment(card["id"], "user", "third")
        comments = self.store.comments_for_card(card["id"])
        self.assertEqual([c["text"] for c in comments],
                         ["first", "second", "third"])
        self.assertEqual([c["id"] for c in comments],
                         sorted(c["id"] for c in comments))

    def test_comments_for_card_is_empty_for_uncommented_card(self):
        card = self.store.create_card("Alpha", feature_id=_fid(self.store))
        self.assertEqual(self.store.comments_for_card(card["id"]), [])

    def test_comments_are_scoped_to_their_card(self):
        a = self.store.create_card("Alpha", feature_id=_fid(self.store))
        b = self.store.create_card("Beta", feature_id=_fid(self.store))
        self.store.add_comment(a["id"], "user", "on alpha")
        self.store.add_comment(b["id"], "user", "on beta")
        self.assertEqual(
            [c["text"] for c in self.store.comments_for_card(a["id"])],
            ["on alpha"])

    def test_send_to_loop_defaults_on(self):
        card = self.store.create_card("Alpha", feature_id=_fid(self.store))
        comment = self.store.add_comment(card["id"], "user", "note")
        self.assertEqual(comment["send_to_loop"], 1)
        listed = self.store.comments_for_card(card["id"])
        self.assertEqual(listed[0]["send_to_loop"], 1)

    def test_set_comment_send_to_loop_flips_the_flag(self):
        card = self.store.create_card("Alpha", feature_id=_fid(self.store))
        comment = self.store.add_comment(card["id"], "user", "note")
        updated = self.store.set_comment_send_to_loop(comment["id"], False)
        self.assertEqual(updated["send_to_loop"], 0)
        self.assertEqual(updated["text"], "note")  # text untouched
        listed = self.store.comments_for_card(card["id"])
        self.assertEqual(listed[0]["send_to_loop"], 0)
        # Flipping back on works too.
        self.store.set_comment_send_to_loop(comment["id"], True)
        listed = self.store.comments_for_card(card["id"])
        self.assertEqual(listed[0]["send_to_loop"], 1)

    def test_set_comment_send_to_loop_unknown_id_raises(self):
        with self.assertRaises(KeyError):
            self.store.set_comment_send_to_loop(999999, False)

    def test_delete_card_removes_its_comment_rows(self):
        card = self.store.create_card("Alpha", feature_id=_fid(self.store))
        self.store.add_comment(card["id"], "user", "note")
        self.store.delete_card(card["id"])
        conn = inspect_connect(self.board_path)
        try:
            count = conn.execute(
                "SELECT COUNT(*) FROM card_comments").fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(count, 0)


if __name__ == "__main__":
    unittest.main()
