#!/usr/bin/env python3
"""Feature archive tests for the board store (ralphman/board): the
archive/unarchive status ops (idempotency, history rows, the in-flight
refusal) and the paged archived listing (paging bounds, ordering, and
the case-insensitive substring title filter).

Run with:  python -m unittest ralphman.tests.board.test_board_features_archive -v
"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "..", "migrations"))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

# Import the migrations package the same way board.py does, so both refer
# to the same module object (and the same schema registry).
try:
    from ralphman import migrations  # noqa: F401
except ImportError:  # running with ralphman/ itself on sys.path
    import migrations  # noqa: F401

import board_migrations  # noqa: E402,F401  (registers the schemas)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from db_template import BoardTemplateMixin  # noqa: E402
from board import FeatureNotFoundError  # noqa: E402


class FeatureArchiveStoreTest(BoardTemplateMixin, unittest.TestCase):
    """Archive/unarchive and the archived listing."""

    # -- archive / unarchive --------------------------------------------------

    def test_archive_sets_status_and_records_history(self):
        feature = self.store.create_feature("Flow")
        archived = self.store.archive_feature(feature["id"])
        self.assertEqual(archived["status"], "archived")
        self.assertEqual(
            [(h["from_column"], h["to_column"], h["reason"])
             for h in self.store.feature_history(feature["id"])],
            [(None, "draft", "create"), ("draft", "archived", "status")])

    def test_unarchive_returns_to_draft_and_records_history(self):
        feature = self.store.create_feature("Flow")
        self.store.update_feature(feature["id"], status="running")
        self.store.archive_feature(feature["id"])
        restored = self.store.unarchive_feature(feature["id"])
        self.assertEqual(restored["status"], "draft")
        self.assertEqual(
            [(h["from_column"], h["to_column"], h["reason"])
             for h in self.store.feature_history(feature["id"])][-1],
            ("archived", "draft", "status"))

    def test_archive_is_idempotent(self):
        feature = self.store.create_feature("Flow")
        self.store.archive_feature(feature["id"])
        before = self.store.get_feature(feature["id"])
        again = self.store.archive_feature(feature["id"])
        self.assertEqual(again, before)
        # No-op re-archive records no extra history row.
        history = self.store.feature_history(feature["id"])
        self.assertEqual([h["reason"] for h in history], ["create",
                                                          "status"])

    def test_unarchive_is_idempotent_on_draft(self):
        feature = self.store.create_feature("Flow")
        before = self.store.get_feature(feature["id"])
        again = self.store.unarchive_feature(feature["id"])
        self.assertEqual(again, before)
        self.assertEqual([h["reason"]
                          for h in self.store.feature_history(feature["id"])],
                         ["create"])

    def test_archive_refused_while_goal_loop_in_flight(self):
        """A feature with a ``wip`` child is refused both transitions
        (same policy as moving a feature out of ``running``)."""
        feature = self.store.create_feature("Flow")
        self.store.create_card("Loop", column="wip",
                               feature_id=feature["id"])
        with self.assertRaises(ValueError):
            self.store.archive_feature(feature["id"])
        self.assertEqual(self.store.get_feature(feature["id"])["status"],
                         "draft")
        # The guard is per-feature: other features archive freely.
        other = self.store.create_feature("Other")
        self.assertEqual(
            self.store.archive_feature(other["id"])["status"], "archived")

    def test_archive_unknown_feature_raises(self):
        with self.assertRaises(FeatureNotFoundError):
            self.store.archive_feature("nope")
        with self.assertRaises(FeatureNotFoundError):
            self.store.unarchive_feature("nope")

    # -- archived listing ------------------------------------------------------

    def test_list_archived_returns_only_archived_most_recent_first(self):
        live = self.store.create_feature("Live")
        first = self.store.create_feature("First")
        second = self.store.create_feature("Second")
        self.store.archive_feature(first["id"])
        self.store.archive_feature(second["id"])
        rows = self.store.list_archived_features(50)
        # ``updated DESC, id DESC``: the most recently updated first.
        self.assertEqual([r["title"] for r in rows], ["Second", "First"])
        self.assertNotIn(live["id"], [r["id"] for r in rows])
        # Lean records: no goal ``cards`` payload, one fixed key set.
        self.assertEqual(set(rows[0]), {"id", "title", "description",
                                        "status", "position",
                                        "needs_attention", "created",
                                        "updated"})

    def test_list_archived_paging(self):
        for name in ("A", "B", "C"):
            feature = self.store.create_feature(name)
            self.store.archive_feature(feature["id"])
        page = self.store.list_archived_features(2, offset=0)
        self.assertEqual([r["title"] for r in page], ["C", "B"])
        page = self.store.list_archived_features(2, offset=2)
        self.assertEqual([r["title"] for r in page], ["A"])
        self.assertEqual(self.store.list_archived_features(0), [])

    def test_list_archived_rejects_bad_paging_args(self):
        for kwargs in ({"limit": -1}, {"limit": 1, "offset": -1},
                       {"limit": True}, {"limit": 1.5},
                       {"limit": "10"}):
            with self.assertRaises(ValueError):
                self.store.list_archived_features(**kwargs)

    def test_list_archived_title_filter_is_partial_word_substring(self):
        keep = self.store.create_feature("Login flow refactor")
        drop = self.store.create_feature("Billing export")
        self.store.archive_feature(keep["id"])
        self.store.archive_feature(drop["id"])
        rows = self.store.list_archived_features(50,
                                                 title_filter="login")
        self.assertEqual([r["id"] for r in rows], [keep["id"]])
        # Substring, not whole-word: "con" hits "context" even though
        # "con" is not a word on its own (the chat archive's contract).
        context = self.store.create_feature("Context window handling")
        self.store.archive_feature(context["id"])
        rows = self.store.list_archived_features(50, title_filter="con")
        self.assertIn(context["id"], [r["id"] for r in rows])
        # No match -> empty page.
        self.assertEqual(self.store.list_archived_features(
            50, title_filter="nonexistentterm"), [])

    def test_list_archived_title_filter_is_case_insensitive(self):
        upper = self.store.create_feature("Upper Case Title")
        mixed = self.store.create_feature("MiXeD CaSe Title")
        self.store.archive_feature(upper["id"])
        self.store.archive_feature(mixed["id"])
        # Both titles match under every casing of the term.
        for term in ("TITLE", "title", "TiTlE"):
            ids = set(r["id"]
                      for r in self.store.list_archived_features(
                          50, title_filter=term))
            self.assertEqual(ids, {upper["id"], mixed["id"]})

    def test_list_archived_title_filter_escapes_like_wildcards(self):
        # A literal percent in the filter matches only literal
        # percents: a LIKE wildcard would otherwise match every title.
        literal = self.store.create_feature("Progress 100% done")
        other = self.store.create_feature("Half measure")
        self.store.archive_feature(literal["id"])
        self.store.archive_feature(other["id"])
        rows = self.store.list_archived_features(50, title_filter="100%")
        self.assertEqual([r["id"] for r in rows], [literal["id"]])
        # The escaped wildcard matches nothing else: the same query
        # does not sweep in titles without a literal percent.
        self.assertNotIn(other["id"], [r["id"] for r in rows])
        # An underscore is literal too: "100_" does not match
        # "100%" (a LIKE "_" would match any single character).
        self.assertEqual(self.store.list_archived_features(
            50, title_filter="100_"), [])

    def test_list_archived_title_filter_matches_literal_special_text(self):
        feature = self.store.create_feature('Beta -"quoted" title')
        self.store.archive_feature(feature["id"])
        rows = self.store.list_archived_features(
            50, title_filter='beta -"quoted"')
        self.assertEqual([r["id"] for r in rows], [feature["id"]])

    def test_list_archived_excludes_unarchived_features(self):
        feature = self.store.create_feature("Flow")
        self.store.archive_feature(feature["id"])
        self.store.unarchive_feature(feature["id"])
        self.assertEqual(self.store.list_archived_features(50), [])


if __name__ == "__main__":
    unittest.main()
