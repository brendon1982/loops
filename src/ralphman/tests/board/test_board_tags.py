#!/usr/bin/env python3
"""Tag tests for the Kanban board storage abstraction
(ralphman/board package).

Split out of the former ``test_board.py`` (goal: split by feature).

Run with:  python -m unittest ralphman.tests.board.test_board_tags -v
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



class BoardTagsTest(BoardTemplateMixin, unittest.TestCase):
    # The shared harness (db_template.BoardTemplateMixin) builds one
    # pre-migrated template per class and copies it per test; setUp
    # provides self.tmpdir / self.board_path / self.store.

    def test_add_tags_creates_tags_and_links(self):
        card = self.store.create_card("Alpha", feature_id=_fid(self.store))
        tags = self.store.add_tags(card["id"], ["urgent", "bug"])
        self.assertEqual(tags, ["bug", "urgent"])
        conn = inspect_connect(self.board_path)
        try:
            names = sorted(r[0] for r in conn.execute("SELECT name FROM tags"))
            links = conn.execute(
                "SELECT COUNT(*) FROM card_tags").fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(names, ["bug", "urgent"])
        self.assertEqual(links, 2)

    def test_add_tags_normalises_names(self):
        card = self.store.create_card("Alpha", feature_id=_fid(self.store))
        tags = self.store.add_tags(card["id"], ["  URGENT ", "Bug"])
        self.assertEqual(tags, ["bug", "urgent"])
        # Normalisation dedupes: one tag row per normalised name.
        conn = inspect_connect(self.board_path)
        try:
            count = conn.execute("SELECT COUNT(*) FROM tags").fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(count, 2)

    def test_add_tags_accepts_a_single_string(self):
        card = self.store.create_card("Alpha", feature_id=_fid(self.store))
        self.assertEqual(self.store.add_tags(card["id"], "urgent"),
                         ["urgent"])

    def test_add_tags_is_idempotent(self):
        card = self.store.create_card("Alpha", feature_id=_fid(self.store))
        self.store.add_tags(card["id"], ["urgent"])
        tags = self.store.add_tags(card["id"], ["urgent"])
        self.assertEqual(tags, ["urgent"])
        conn = inspect_connect(self.board_path)
        try:
            links = conn.execute(
                "SELECT COUNT(*) FROM card_tags").fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(links, 1)

    def test_add_tags_unknown_card_raises(self):
        with self.assertRaises(CardNotFoundError):
            self.store.add_tags("nope", ["urgent"])

    def test_add_tags_empty_names_is_a_noop(self):
        card = self.store.create_card("Alpha", feature_id=_fid(self.store))
        self.assertEqual(self.store.add_tags(card["id"], []), [])
        self.assertEqual(self.store.add_tags(card["id"], ["  ", ""]), [])

    def test_remove_tags_detaches_but_keeps_the_name(self):
        card = self.store.create_card("Alpha", feature_id=_fid(self.store))
        self.store.add_tags(card["id"], ["urgent", "bug"])
        remaining = self.store.remove_tags(card["id"], ["urgent"])
        self.assertEqual(remaining, ["bug"])
        conn = inspect_connect(self.board_path)
        try:
            names = sorted(r[0] for r in conn.execute("SELECT name FROM tags"))
        finally:
            conn.close()
        # The orphan tag name survives deletion of the link.
        self.assertEqual(names, ["bug", "urgent"])

    def test_remove_tags_unknown_tag_is_a_noop(self):
        card = self.store.create_card("Alpha", feature_id=_fid(self.store))
        self.store.add_tags(card["id"], ["urgent"])
        self.assertEqual(self.store.remove_tags(card["id"], ["nope"]),
                         ["urgent"])

    def test_remove_tags_unknown_card_raises(self):
        with self.assertRaises(CardNotFoundError):
            self.store.remove_tags("nope", ["urgent"])

    def test_tags_for_card_is_alphabetical_and_empty_when_untagged(self):
        card = self.store.create_card("Alpha", feature_id=_fid(self.store))
        self.assertEqual(self.store.tags_for_card(card["id"]), [])
        self.store.add_tags(card["id"], ["zeta", "alpha", "mid"])
        self.assertEqual(self.store.tags_for_card(card["id"]),
                         ["alpha", "mid", "zeta"])

    def test_cards_with_tag_filters_in_board_order(self):
        a = self.store.create_card("Alpha", feature_id=_fid(self.store))
        b = self.store.create_card("Beta", column="todo", feature_id=_fid(self.store))
        self.store.create_card("Gamma", feature_id=_fid(self.store))  # untagged
        self.store.add_tags(a["id"], ["urgent"])
        self.store.add_tags(b["id"], ["URGENT "])  # normalised match
        cards = self.store.cards_with_tag("urgent")
        self.assertEqual([c["id"] for c in cards], [a["id"], b["id"]])

    def test_cards_with_tag_unknown_tag_is_empty(self):
        self.store.create_card("Alpha", feature_id=_fid(self.store))
        self.assertEqual(self.store.cards_with_tag("nope"), [])

    def test_delete_card_removes_its_card_tags_rows(self):
        card = self.store.create_card("Alpha", feature_id=_fid(self.store))
        self.store.add_tags(card["id"], ["urgent"])
        self.store.delete_card(card["id"])
        conn = inspect_connect(self.board_path)
        try:
            links = conn.execute(
                "SELECT COUNT(*) FROM card_tags").fetchone()[0]
            names = [r[0] for r in conn.execute("SELECT name FROM tags")]
        finally:
            conn.close()
        self.assertEqual(links, 0)
        # Orphan tag names may remain.
        self.assertEqual(names, ["urgent"])


if __name__ == "__main__":
    unittest.main()
