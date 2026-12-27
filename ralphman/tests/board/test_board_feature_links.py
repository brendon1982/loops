#!/usr/bin/env python3
"""Feature link tests (kinds, cycle detection, removal) for the board
store abstraction (ralphman/board package).

The feature-level counterpart of ``test_board_links.py``: the same
relation rules (LINK_KINDS, no self-links, cycle refusal for
depends_on — the sole sequencing edge — related_to exemption), keyed
on feature ids.

Run with:  python -m unittest ralphman.tests.board.test_board_feature_links -v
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
# to the same module object (and the same schema registry).
try:
    from ralphman import migrations
except ImportError:  # running with ralphman/ itself on sys.path
    import migrations

import board_migrations  # noqa: E402,F401  (registers the schemas)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from db_template import BoardTemplateMixin  # noqa: E402
from board import FeatureNotFoundError  # noqa: E402


def _fid(store, title="Feature"):
    """Create a feature and return its id."""
    return store.create_feature(title)["id"]


class BoardFeatureLinksTest(BoardTemplateMixin, unittest.TestCase):
    # The shared harness (db_template.BoardTemplateMixin) builds one
    # pre-migrated template per class and copies it per test; setUp
    # provides self.tmpdir / self.board_path / self.store.

    def test_add_feature_link_records_the_relation(self):
        a = _fid(self.store, "Alpha")
        b = _fid(self.store, "Beta")
        links = self.store.add_feature_link(a, b, "depends_on")
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0]["from_id"], a)
        self.assertEqual(links[0]["to_id"], b)
        self.assertEqual(links[0]["kind"], "depends_on")
        self.assertEqual(links[0]["direction"], "out")

    def test_links_for_feature_shows_both_directions(self):
        a = _fid(self.store, "Alpha")
        b = _fid(self.store, "Beta")
        self.store.add_feature_link(a, b, "depends_on")
        self.store.add_feature_link(b, a, "related_to")
        a_links = self.store.links_for_feature(a)
        directions = {link["kind"]: link["direction"] for link in a_links}
        self.assertEqual(directions, {"depends_on": "out", "related_to": "in"})
        b_links = self.store.links_for_feature(b)
        directions = {link["kind"]: link["direction"] for link in b_links}
        self.assertEqual(directions, {"depends_on": "in", "related_to": "out"})

    def test_links_for_feature_is_empty_for_unlinked_feature(self):
        a = _fid(self.store)
        self.assertEqual(self.store.links_for_feature(a), [])

    def test_add_feature_link_duplicate_is_idempotent(self):
        a = _fid(self.store)
        b = _fid(self.store)
        self.store.add_feature_link(a, b, "depends_on")
        links = self.store.add_feature_link(a, b, "depends_on")
        self.assertEqual(len(links), 1)

    def test_add_feature_link_same_pair_different_kind_is_allowed(self):
        a = _fid(self.store)
        b = _fid(self.store)
        self.store.add_feature_link(a, b, "depends_on")
        links = self.store.add_feature_link(a, b, "related_to")
        self.assertEqual(len(links), 2)

    def test_add_feature_link_invalid_kind_raises(self):
        a = _fid(self.store)
        b = _fid(self.store)
        with self.assertRaises(ValueError):
            self.store.add_feature_link(a, b, "nope")
        # "blocks" was retired: only depends_on and related_to exist.
        with self.assertRaises(ValueError):
            self.store.add_feature_link(a, b, "blocks")

    def test_add_feature_link_unknown_feature_raises(self):
        a = _fid(self.store)
        with self.assertRaises(FeatureNotFoundError):
            self.store.add_feature_link(a, "nope", "depends_on")
        with self.assertRaises(FeatureNotFoundError):
            self.store.add_feature_link("nope", a, "depends_on")

    def test_add_self_feature_link_raises_for_every_kind(self):
        a = _fid(self.store)
        for kind in ("depends_on", "related_to"):
            with self.assertRaises(ValueError):
                self.store.add_feature_link(a, a, kind)

    def test_add_depends_on_link_creating_two_feature_cycle_raises(self):
        a = _fid(self.store, "Alpha")
        b = _fid(self.store, "Beta")
        self.store.add_feature_link(a, b, "depends_on")
        with self.assertRaises(ValueError) as ctx:
            self.store.add_feature_link(b, a, "depends_on")
        self.assertIn("cycle", str(ctx.exception))

    def test_add_feature_link_creating_three_feature_cycle_raises(self):
        a = _fid(self.store, "Alpha")
        b = _fid(self.store, "Beta")
        c = _fid(self.store, "Gamma")
        self.store.add_feature_link(a, b, "depends_on")
        self.store.add_feature_link(b, c, "depends_on")
        with self.assertRaises(ValueError):
            self.store.add_feature_link(c, a, "depends_on")

    def test_related_to_feature_links_are_exempt_from_cycle_detection(self):
        a = _fid(self.store, "Alpha")
        b = _fid(self.store, "Beta")
        self.store.add_feature_link(a, b, "related_to")
        # Symmetric related_to in both directions is fine.
        links = self.store.add_feature_link(b, a, "related_to")
        self.assertEqual(len(links), 2)

    def test_remove_feature_link_by_pair(self):
        a = _fid(self.store)
        b = _fid(self.store)
        self.store.add_feature_link(a, b, "depends_on")
        self.store.add_feature_link(a, b, "related_to")
        links = self.store.remove_feature_link(a, b, kind="depends_on")
        self.assertEqual([lnk["kind"] for lnk in links], ["related_to"])

    def test_remove_feature_link_without_kind_removes_all_kinds_either_direction(self):
        a = _fid(self.store)
        b = _fid(self.store)
        self.store.add_feature_link(a, b, "depends_on")
        self.store.add_feature_link(b, a, "related_to")
        links = self.store.remove_feature_link(a, b)
        self.assertEqual(links, [])

    def test_remove_feature_link_without_target_removes_all_of_kind_either_direction(self):
        a = _fid(self.store, "Alpha")
        b = _fid(self.store, "Beta")
        c = _fid(self.store, "Gamma")
        self.store.add_feature_link(a, b, "depends_on")
        self.store.add_feature_link(c, a, "depends_on")
        self.store.add_feature_link(a, b, "related_to")
        links = self.store.remove_feature_link(a, kind="depends_on")
        self.assertEqual([lnk["kind"] for lnk in links], ["related_to"])
        self.assertEqual(links[0]["direction"], "out")
        b_links = self.store.links_for_feature(b)
        self.assertEqual([lnk["kind"] for lnk in b_links], ["related_to"])
        self.assertEqual(b_links[0]["direction"], "in")

    def test_remove_feature_link_without_kind_or_target_removes_everything(self):
        a = _fid(self.store)
        b = _fid(self.store)
        self.store.add_feature_link(a, b, "depends_on")
        self.store.add_feature_link(b, a, "related_to")
        links = self.store.remove_feature_link(a)
        self.assertEqual(links, [])

    def test_remove_feature_link_unknown_link_is_a_noop(self):
        a = _fid(self.store)
        b = _fid(self.store)
        links = self.store.remove_feature_link(a, b, kind="depends_on")
        self.assertEqual(links, [])

    def test_remove_feature_link_invalid_kind_raises(self):
        a = _fid(self.store)
        b = _fid(self.store)
        with self.assertRaises(ValueError):
            self.store.remove_feature_link(a, b, kind="nope")

    def test_remove_feature_link_unknown_feature_raises(self):
        with self.assertRaises(FeatureNotFoundError):
            self.store.remove_feature_link("nope", kind="depends_on")

    def test_delete_feature_removes_its_link_rows(self):
        a = _fid(self.store, "Alpha")
        b = _fid(self.store, "Beta")
        self.store.add_feature_link(a, b, "depends_on")
        self.store.add_feature_link(b, a, "related_to")
        self.store.delete_feature(a)
        conn = inspect_connect(self.board_path)
        try:
            count = conn.execute(
                "SELECT COUNT(*) FROM feature_links").fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(count, 0)

    def test_blocked_features_lists_unmet_predecessors(self):
        blocked = _fid(self.store, "Blocked")
        dep = _fid(self.store, "Dep")
        done = _fid(self.store, "Done")
        self.store.add_feature_link(blocked, dep, "depends_on")
        self.store.add_feature_link(blocked, done, "depends_on")
        self.store.update_feature(done, status="complete")
        result = self.store.blocked_features()
        self.assertEqual([f["id"] for f in result], [blocked])
        self.assertEqual([d["id"] for d in result[0]["blocked_by"]], [dep])

    def test_blocked_features_empty_when_predecessor_complete(self):
        blocked = _fid(self.store, "Blocked")
        dep = _fid(self.store, "Dep")
        self.store.add_feature_link(blocked, dep, "depends_on")
        # While the predecessor is not complete, the link shows as unmet.
        result = self.store.blocked_features()
        self.assertEqual([f["id"] for f in result], [blocked])
        self.assertEqual([d["id"] for d in result[0]["blocked_by"]], [dep])
        self.store.update_feature(dep, status="complete")
        self.assertEqual(self.store.blocked_features(), [])

    def test_blocked_features_archived_predecessor_still_gates(self):
        # Archiving does NOT lift the gate: 'archived' is not
        # 'complete', so the dependents stay blocked, and the link
        # rows survive archiving (they are history, like card_history).
        blocked = _fid(self.store, "Blocked")
        dep = _fid(self.store, "Dep")
        self.store.add_feature_link(blocked, dep, "depends_on")
        self.store.archive_feature(dep)
        self.assertEqual(len(self.store.links_for_feature(dep)), 1)
        result = self.store.blocked_features()
        self.assertEqual([f["id"] for f in result], [blocked])
        self.assertEqual([d["id"] for d in result[0]["blocked_by"]], [dep])

    def test_blocked_features_excludes_archived_feature_itself(self):
        # An archived feature's own blocked state is moot (nothing
        # runs on it): it is excluded from the blocked roster even
        # while its predecessor is unmet.
        feature = _fid(self.store, "Archived blocked")
        dep = _fid(self.store, "Dep")
        self.store.add_feature_link(feature, dep, "depends_on")
        self.store.archive_feature(feature)
        self.assertEqual(self.store.blocked_features(), [])

    def test_blocked_features_ignores_related_to_links(self):
        a = _fid(self.store, "Alpha")
        b = _fid(self.store, "Beta")
        self.store.add_feature_link(a, b, "related_to")
        self.assertEqual(self.store.blocked_features(), [])


if __name__ == "__main__":
    unittest.main()
