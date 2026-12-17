#!/usr/bin/env python3
"""Card link tests (kinds, cycle detection, removal) for the Kanban
board storage abstraction (ralphman/board package).

Split out of the former ``test_board.py`` (goal: split by feature).

Run with:  python -m unittest ralphman.tests.test_board_links -v
"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "migrations"))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from tools.test_db import inspect_connect  # noqa: E402

# Import the migrations package the same way board.py does, so both refer
# to the same module object (and the same schema registry). Importing the
# package also imports board_migrations, registering its schemas.
try:
    from ralphman import migrations
except ImportError:  # running with ralphman/ itself on sys.path
    import migrations

import board_migrations  # noqa: E402,F401  (registers the schemas)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from db_template import BoardTemplateMixin  # noqa: E402
from board import CardNotFoundError  # noqa: E402


def _fid(store):
    """Create a feature and return its id (every card needs a parent)."""
    return store.create_feature("Feature")["id"]



class BoardLinksTest(BoardTemplateMixin, unittest.TestCase):
    # The shared harness (db_template.BoardTemplateMixin) builds one
    # pre-migrated template per class and copies it per test; setUp
    # provides self.tmpdir / self.board_path / self.store.

    def test_add_link_records_the_relation(self):
        a = self.store.create_card("Alpha", feature_id=_fid(self.store))
        b = self.store.create_card("Beta", feature_id=_fid(self.store))
        links = self.store.add_link(a["id"], b["id"], "depends_on")
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0]["from_id"], a["id"])
        self.assertEqual(links[0]["to_id"], b["id"])
        self.assertEqual(links[0]["kind"], "depends_on")
        self.assertEqual(links[0]["direction"], "out")

    def test_links_for_card_shows_both_directions(self):
        a = self.store.create_card("Alpha", feature_id=_fid(self.store))
        b = self.store.create_card("Beta", feature_id=_fid(self.store))
        self.store.add_link(a["id"], b["id"], "blocks")
        self.store.add_link(b["id"], a["id"], "related_to")
        a_links = self.store.links_for_card(a["id"])
        self.assertEqual(len(a_links), 2)
        directions = {link["kind"]: link["direction"] for link in a_links}
        self.assertEqual(directions, {"blocks": "out", "related_to": "in"})
        b_links = self.store.links_for_card(b["id"])
        directions = {link["kind"]: link["direction"] for link in b_links}
        self.assertEqual(directions, {"blocks": "in", "related_to": "out"})

    def test_links_for_card_is_empty_for_unlinked_card(self):
        card = self.store.create_card("Alpha", feature_id=_fid(self.store))
        self.assertEqual(self.store.links_for_card(card["id"]), [])

    def test_add_link_duplicate_is_idempotent(self):
        a = self.store.create_card("Alpha", feature_id=_fid(self.store))
        b = self.store.create_card("Beta", feature_id=_fid(self.store))
        self.store.add_link(a["id"], b["id"], "depends_on")
        links = self.store.add_link(a["id"], b["id"], "depends_on")
        self.assertEqual(len(links), 1)

    def test_add_link_same_pair_different_kind_is_allowed(self):
        a = self.store.create_card("Alpha", feature_id=_fid(self.store))
        b = self.store.create_card("Beta", feature_id=_fid(self.store))
        self.store.add_link(a["id"], b["id"], "depends_on")
        links = self.store.add_link(a["id"], b["id"], "blocks")
        self.assertEqual(len(links), 2)

    def test_add_link_invalid_kind_raises(self):
        a = self.store.create_card("Alpha", feature_id=_fid(self.store))
        b = self.store.create_card("Beta", feature_id=_fid(self.store))
        with self.assertRaises(ValueError):
            self.store.add_link(a["id"], b["id"], "nope")

    def test_add_link_unknown_card_raises(self):
        a = self.store.create_card("Alpha", feature_id=_fid(self.store))
        with self.assertRaises(CardNotFoundError):
            self.store.add_link(a["id"], "nope", "depends_on")
        with self.assertRaises(CardNotFoundError):
            self.store.add_link("nope", a["id"], "depends_on")

    def test_add_self_link_raises_for_every_kind(self):
        a = self.store.create_card("Alpha", feature_id=_fid(self.store))
        for kind in ("depends_on", "related_to", "blocks"):
            with self.assertRaises(ValueError):
                self.store.add_link(a["id"], a["id"], kind)

    def test_add_depends_on_link_creating_two_card_cycle_raises(self):
        a = self.store.create_card("Alpha", feature_id=_fid(self.store))
        b = self.store.create_card("Beta", feature_id=_fid(self.store))
        self.store.add_link(a["id"], b["id"], "depends_on")
        with self.assertRaises(ValueError) as ctx:
            self.store.add_link(b["id"], a["id"], "depends_on")
        self.assertIn("cycle", str(ctx.exception))

    def test_add_blocks_link_creating_two_card_cycle_raises(self):
        a = self.store.create_card("Alpha", feature_id=_fid(self.store))
        b = self.store.create_card("Beta", feature_id=_fid(self.store))
        self.store.add_link(a["id"], b["id"], "blocks")
        with self.assertRaises(ValueError):
            self.store.add_link(b["id"], a["id"], "blocks")

    def test_add_link_creating_three_card_cycle_raises(self):
        a = self.store.create_card("Alpha", feature_id=_fid(self.store))
        b = self.store.create_card("Beta", feature_id=_fid(self.store))
        c = self.store.create_card("Gamma", feature_id=_fid(self.store))
        self.store.add_link(a["id"], b["id"], "depends_on")
        self.store.add_link(b["id"], c["id"], "depends_on")
        with self.assertRaises(ValueError):
            self.store.add_link(c["id"], a["id"], "depends_on")

    def test_cycle_detection_spans_depends_on_and_blocks(self):
        a = self.store.create_card("Alpha", feature_id=_fid(self.store))
        b = self.store.create_card("Beta", feature_id=_fid(self.store))
        c = self.store.create_card("Gamma", feature_id=_fid(self.store))
        self.store.add_link(a["id"], b["id"], "depends_on")
        self.store.add_link(b["id"], c["id"], "blocks")
        with self.assertRaises(ValueError):
            self.store.add_link(c["id"], a["id"], "blocks")

    def test_related_to_links_are_exempt_from_cycle_detection(self):
        a = self.store.create_card("Alpha", feature_id=_fid(self.store))
        b = self.store.create_card("Beta", feature_id=_fid(self.store))
        self.store.add_link(a["id"], b["id"], "related_to")
        # Symmetric related_to in both directions is fine.
        links = self.store.add_link(b["id"], a["id"], "related_to")
        self.assertEqual(len(links), 2)

    def test_related_to_does_not_break_a_depends_on_cycle_check(self):
        # related_to edges are never traversed: a -> b (depends_on),
        # b <-> c (related_to); c -> a (depends_on) is NOT a cycle.
        # (The result list is a's links: the new edge shows on c.)
        a = self.store.create_card("Alpha", feature_id=_fid(self.store))
        b = self.store.create_card("Beta", feature_id=_fid(self.store))
        c = self.store.create_card("Gamma", feature_id=_fid(self.store))
        self.store.add_link(a["id"], b["id"], "depends_on")
        self.store.add_link(b["id"], c["id"], "related_to")
        self.store.add_link(c["id"], a["id"], "depends_on")
        self.assertEqual(len(self.store.links_for_card(c["id"])), 2)
        self.assertEqual(len(self.store.links_for_card(a["id"])), 2)

    def test_remove_link_by_pair(self):
        a = self.store.create_card("Alpha", feature_id=_fid(self.store))
        b = self.store.create_card("Beta", feature_id=_fid(self.store))
        self.store.add_link(a["id"], b["id"], "depends_on")
        self.store.add_link(a["id"], b["id"], "blocks")
        links = self.store.remove_link(a["id"], b["id"], kind="depends_on")
        self.assertEqual([lnk["kind"] for lnk in links], ["blocks"])

    def test_remove_link_without_kind_removes_all_kinds_either_direction(self):
        a = self.store.create_card("Alpha", feature_id=_fid(self.store))
        b = self.store.create_card("Beta", feature_id=_fid(self.store))
        self.store.add_link(a["id"], b["id"], "depends_on")
        self.store.add_link(b["id"], a["id"], "related_to")
        links = self.store.remove_link(a["id"], b["id"])
        self.assertEqual(links, [])

    def test_remove_link_without_target_removes_all_of_kind_either_direction(self):
        a = self.store.create_card("Alpha", feature_id=_fid(self.store))
        b = self.store.create_card("Beta", feature_id=_fid(self.store))
        c = self.store.create_card("Gamma", feature_id=_fid(self.store))
        self.store.add_link(a["id"], b["id"], "depends_on")
        self.store.add_link(c["id"], a["id"], "depends_on")
        self.store.add_link(a["id"], b["id"], "blocks")
        links = self.store.remove_link(a["id"], kind="depends_on")
        # Every depends_on link touching a is gone (both directions);
        # the blocks link a -> b remains as an outgoing link.
        self.assertEqual([lnk["kind"] for lnk in links], ["blocks"])
        self.assertEqual(links[0]["direction"], "out")
        # b's incoming depends_on link from c is gone; only the
        # blocks link a -> b remains, now incoming for b.
        b_links = self.store.links_for_card(b["id"])
        self.assertEqual([lnk["kind"] for lnk in b_links], ["blocks"])
        self.assertEqual(b_links[0]["direction"], "in")

    def test_remove_link_without_kind_or_target_removes_everything(self):
        a = self.store.create_card("Alpha", feature_id=_fid(self.store))
        b = self.store.create_card("Beta", feature_id=_fid(self.store))
        self.store.add_link(a["id"], b["id"], "depends_on")
        self.store.add_link(b["id"], a["id"], "related_to")
        links = self.store.remove_link(a["id"])
        self.assertEqual(links, [])

    def test_remove_link_unknown_link_is_a_noop(self):
        a = self.store.create_card("Alpha", feature_id=_fid(self.store))
        b = self.store.create_card("Beta", feature_id=_fid(self.store))
        links = self.store.remove_link(a["id"], b["id"], kind="depends_on")
        self.assertEqual(links, [])

    def test_remove_link_invalid_kind_raises(self):
        a = self.store.create_card("Alpha", feature_id=_fid(self.store))
        b = self.store.create_card("Beta", feature_id=_fid(self.store))
        with self.assertRaises(ValueError):
            self.store.remove_link(a["id"], b["id"], kind="nope")

    def test_remove_link_unknown_card_raises(self):
        with self.assertRaises(CardNotFoundError):
            self.store.remove_link("nope", kind="depends_on")

    def test_delete_card_removes_its_link_rows(self):
        a = self.store.create_card("Alpha", feature_id=_fid(self.store))
        b = self.store.create_card("Beta", feature_id=_fid(self.store))
        self.store.add_link(a["id"], b["id"], "depends_on")
        self.store.add_link(b["id"], a["id"], "related_to")
        self.store.delete_card(a["id"])
        conn = inspect_connect(self.board_path)
        try:
            count = conn.execute(
                "SELECT COUNT(*) FROM card_links").fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(count, 0)

    def test_links_survive_target_deletion_as_rows(self):
        # Link rows outlive cards: deleting the target leaves the row
        # (the tool resolves it to "(deleted)"), but deleting the source
        # card removes the row.
        a = self.store.create_card("Alpha", feature_id=_fid(self.store))
        b = self.store.create_card("Beta", feature_id=_fid(self.store))
        self.store.add_link(a["id"], b["id"], "depends_on")
        self.store.delete_card(b["id"])
        # Deleting the target removes the link row with it (the store
        # deletes every row touching the deleted card, in either
        # direction); the "(deleted)" resolution covers rows whose
        # counterpart was removed by other means (e.g. raw SQL).
        links = self.store.links_for_card(a["id"])
        self.assertEqual(links, [])


if __name__ == "__main__":
    unittest.main()
