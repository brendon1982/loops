#!/usr/bin/env python3
"""Card history tests for the Kanban board storage abstraction
(ralphman/board package).

Split out of the former ``test_board.py`` (goal: split by feature).

Run with:  python -m unittest ralphman.tests.board.test_board_history -v
"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "..", "migrations"))

# Import the migrations package the same way board.py does, so both refer
# to the same module object (and the same schema registry). Importing the
# package also imports board_migrations, registering its schemas.
try:
    from ralphman import migrations
except ImportError:  # running with ralphman/ itself on sys.path
    import migrations

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import board_migrations  # noqa: E402,F401  (registers the schemas)
from board._common import FeatureNotFoundError  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from db_template import BoardTemplateMixin  # noqa: E402


def _fid(store):
    """Create a feature and return its id (every card needs a parent)."""
    return store.create_feature("Feature")["id"]



class BoardHistoryTest(BoardTemplateMixin, unittest.TestCase):
    # The shared harness (db_template.BoardTemplateMixin) builds one
    # pre-migrated template per class and copies it per test; setUp
    # provides self.tmpdir / self.board_path / self.store.

    def test_create_card_writes_history_row(self):
        card = self.store.create_card("A", feature_id=_fid(self.store))
        history = self.store.card_history(card["id"])
        self.assertEqual(len(history), 1)
        row = history[0]
        self.assertEqual(row["card_id"], card["id"])
        self.assertIsNone(row["from_column"])
        self.assertEqual(row["to_column"], "backlog")
        self.assertEqual(row["reason"], "create")
        self.assertIsNone(row["exit_status"])
        self.assertIsNone(row["error"])
        self.assertGreater(row["created"], 0)

    def test_move_writes_history_with_from_to_and_reason(self):
        card = self.store.create_card("A", feature_id=_fid(self.store))
        self.store.move_card(card["id"], "todo", reason="user")
        self.store.move_card(card["id"], "wip", reason="scheduler",
                             exit_status="running")
        self.store.move_card(card["id"], "failed", reason="stop",
                             exit_status="failed", error="user stopped")
        history = self.store.card_history(card["id"])
        self.assertEqual(len(history), 4)
        create, to_todo, to_wip, to_failed = history
        self.assertEqual((create["from_column"], create["to_column"]),
                         (None, "backlog"))
        self.assertEqual((to_todo["from_column"], to_todo["to_column"]),
                         ("backlog", "todo"))
        self.assertEqual(to_todo["reason"], "user")
        self.assertEqual((to_wip["from_column"], to_wip["to_column"]),
                         ("todo", "wip"))
        self.assertEqual(to_wip["reason"], "scheduler")
        self.assertEqual(to_wip["exit_status"], "running")
        self.assertEqual((to_failed["from_column"], to_failed["to_column"]),
                         ("wip", "failed"))
        self.assertEqual(to_failed["reason"], "stop")
        self.assertEqual(to_failed["exit_status"], "failed")
        self.assertEqual(to_failed["error"], "user stopped")

    def test_card_history_is_oldest_first(self):
        card = self.store.create_card("A", feature_id=_fid(self.store))
        self.store.move_card(card["id"], "todo")
        self.store.move_card(card["id"], "done")
        history = self.store.card_history(card["id"])
        ids = [row["id"] for row in history]
        self.assertEqual(ids, sorted(ids))

    def test_history_survives_card_deletion(self):
        card = self.store.create_card("A", feature_id=_fid(self.store))
        self.store.move_card(card["id"], "todo")
        self.store.delete_card(card["id"])
        history = self.store.card_history(card["id"])
        self.assertEqual(len(history), 2)
        self.assertEqual(history[0]["reason"], "create")
        self.assertEqual(history[1]["to_column"], "todo")

    def test_board_history_is_newest_first(self):
        a = self.store.create_card("A", feature_id=_fid(self.store))
        b = self.store.create_card("B", feature_id=_fid(self.store))
        self.store.move_card(a["id"], "todo")
        self.store.move_card(b["id"], "todo")
        history = self.store.board_history()
        ids = [row["id"] for row in history]
        self.assertEqual(ids, sorted(ids, reverse=True))
        # Newest first: b's move is the most recent row.
        self.assertEqual(history[0]["card_id"], b["id"])

    def test_board_history_paging(self):
        # Every card is feature-scoped, so the feature's own ``create``
        # history row (features reuse the card_history table) precedes
        # the card's rows: 4 rows total.
        a = self.store.create_card("A", feature_id=_fid(self.store))
        self.store.move_card(a["id"], "todo")
        self.store.move_card(a["id"], "done")
        page1 = self.store.board_history(limit=2, offset=0)
        page2 = self.store.board_history(limit=2, offset=2)
        self.assertEqual(len(page1), 2)
        self.assertEqual(len(page2), 2)
        self.assertEqual(page1[0]["id"], 4)  # newest (->done)
        self.assertEqual(page1[1]["id"], 3)  # ->todo
        self.assertEqual(page2[0]["id"], 2)  # card create
        self.assertEqual(page2[1]["id"], 1)  # oldest (feature create)
        # No overlap between pages.
        self.assertEqual({r["id"] for r in page1} & {r["id"] for r in page2},
                         set())

    def test_board_history_rejects_negative_paging(self):
        with self.assertRaises(ValueError):
            self.store.board_history(limit=-1)
        with self.assertRaises(ValueError):
            self.store.board_history(offset=-1)

    def test_failure_move_with_attention_flag_writes_both_rows(self):
        # The scheduler's failure move flips the feature flag in the
        # same transaction as the card move: both history rows exist
        # from the start, the feature row keyed by the feature id.
        feature_id = _fid(self.store)
        card = self.store.create_card("A", feature_id=feature_id)
        self.store.move_card(card["id"], "wip", reason="scheduler",
                             exit_status="running")
        self.store.move_card(card["id"], "failed", reason="scheduler",
                             flag_feature_attention=feature_id)
        self.assertEqual(
            self.store.get_feature(feature_id)["needs_attention"], 1)
        goal_rows = self.store.card_history(card["id"])
        self.assertEqual([r["reason"] for r in goal_rows],
                         ["create", "scheduler", "scheduler"])
        feature_rows = self.store.card_history(feature_id)
        attention = [r for r in feature_rows
                     if r["reason"] == "attention_set"]
        self.assertEqual(len(attention), 1)
        self.assertEqual(attention[0]["card_id"], feature_id)
        self.assertEqual(attention[0]["from_column"], "draft")
        self.assertEqual(attention[0]["to_column"], "draft")

    def test_failure_move_with_flag_already_set_writes_no_second_row(self):
        feature_id = _fid(self.store)
        card = self.store.create_card("A", feature_id=feature_id)
        self.store.move_card(card["id"], "wip", reason="scheduler",
                             exit_status="running")
        self.store.move_card(card["id"], "failed", reason="scheduler",
                             flag_feature_attention=feature_id)
        self.store.update_feature(feature_id, status="draft")
        self.store.move_card(card["id"], "wip", reason="scheduler",
                             exit_status="running")
        self.store.move_card(card["id"], "failed", reason="scheduler",
                             flag_feature_attention=feature_id)
        rows = [r for r in self.store.card_history(feature_id)
                if r["reason"] == "attention_set"]
        self.assertEqual(len(rows), 1)

    def test_set_feature_attention_records_flip_rows(self):
        feature_id = _fid(self.store)
        before = len(self.store.card_history(feature_id))
        self.store.set_feature_attention(feature_id, True)
        self.assertEqual(
            self.store.get_feature(feature_id)["needs_attention"], 1)
        set_rows = [r for r in self.store.card_history(feature_id)
                    if r["reason"] == "attention_set"]
        self.assertEqual(len(set_rows), 1)
        # Setting an already-set flag is a no-op: no row, flag stays.
        self.store.set_feature_attention(feature_id, True)
        self.assertEqual(len(self.store.card_history(feature_id)),
                         before + 1)
        self.store.set_feature_attention(feature_id, False)
        self.assertEqual(
            self.store.get_feature(feature_id)["needs_attention"], 0)
        cleared = [r for r in self.store.card_history(feature_id)
                   if r["reason"] == "attention_cleared"]
        self.assertEqual(len(cleared), 1)
        # Clearing an already-cleared flag writes nothing at all.
        self.store.set_feature_attention(feature_id, False)
        self.assertEqual(len(self.store.card_history(feature_id)),
                         before + 2)

    def test_set_feature_attention_unknown_feature_raises(self):
        with self.assertRaises(FeatureNotFoundError):
            self.store.set_feature_attention("nope", True)


if __name__ == "__main__":
    unittest.main()
