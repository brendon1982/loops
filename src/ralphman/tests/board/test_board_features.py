#!/usr/bin/env python3
"""Feature CRUD, scoping, rollup, and deletion-policy tests for the
Kanban board storage abstraction (ralphman/board package).

Split out of the former ``test_board.py`` (goal: split by feature).

Run with:  python -m unittest ralphman.tests.board.test_board_features -v
"""

from __future__ import annotations

import json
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
from board import (  # noqa: E402
    FEATURE_STATUSES,
    BoardStore,
    CardNotFoundError,
    FeatureNotFoundError,
)


class FeatureStoreTest(BoardTemplateMixin, unittest.TestCase):
    """Feature CRUD, scoping, rollup, deletion policy, and FTS."""

    # -- CRUD ----------------------------------------------------------------

    def test_new_store_has_no_features(self):
        self.assertEqual(self.store.list_features(), [])
        self.assertEqual(self.store.features_by_status(),
                         {name: [] for name in FEATURE_STATUSES})

    def test_create_feature_defaults(self):
        feature = self.store.create_feature("Login flow")
        self.assertTrue(feature["id"])
        self.assertEqual(feature["title"], "Login flow")
        self.assertEqual(feature["description"], "")
        self.assertEqual(feature["status"], "draft")
        self.assertEqual(feature["position"], 1.0)
        self.assertEqual(feature["needs_attention"], 0)
        self.assertIsNone(feature["worktree_path"])
        self.assertIsNone(feature["branch"])
        self.assertIsNone(feature["base_sha"])

    def test_create_feature_empty_title_raises(self):
        with self.assertRaises(ValueError):
            self.store.create_feature("   ")

    def test_create_feature_invalid_status_raises(self):
        with self.assertRaises(ValueError):
            self.store.create_feature("T", status="nope")

    def test_create_feature_positions_append(self):
        first = self.store.create_feature("First")
        second = self.store.create_feature("Second")
        self.assertEqual([first["position"], second["position"]], [1.0, 2.0])

    def test_create_feature_with_explicit_position(self):
        feature = self.store.create_feature("First", position=5.5)
        self.assertEqual(feature["position"], 5.5)

    def test_get_unknown_feature_raises(self):
        with self.assertRaises(FeatureNotFoundError):
            self.store.get_feature("nope")

    def test_update_feature_fields(self):
        feature = self.store.create_feature("Old", "old desc")
        updated = self.store.update_feature(feature["id"], title="New",
                                            description="new desc",
                                            needs_attention=1)
        self.assertEqual(updated["title"], "New")
        self.assertEqual(updated["description"], "new desc")
        self.assertEqual(updated["needs_attention"], 1)
        self.assertGreaterEqual(updated["updated"], feature["updated"])

    def test_update_feature_blank_title_raises(self):
        feature = self.store.create_feature("Old")
        with self.assertRaises(ValueError):
            self.store.update_feature(feature["id"], title="  ")

    def test_update_feature_invalid_status_raises(self):
        feature = self.store.create_feature("Old")
        with self.assertRaises(ValueError):
            self.store.update_feature(feature["id"], status="nope")

    def test_update_feature_attention_status_raises(self):
        # ``attention`` is retired (feature attention is the
        # needs_attention flag now): it is no longer a valid write
        # target, only a stranded status the startup remap recognises.
        feature = self.store.create_feature("Old")
        with self.assertRaises(ValueError):
            self.store.update_feature(feature["id"], status="attention")

    def test_update_unknown_feature_raises(self):
        with self.assertRaises(FeatureNotFoundError):
            self.store.update_feature("nope", title="x")

    def test_list_features_orders_by_position(self):
        self.store.create_feature("Second", position=2.0)
        self.store.create_feature("First", position=1.0)
        self.assertEqual([f["title"] for f in self.store.list_features()],
                         ["First", "Second"])

    def test_features_by_status_groups_in_status_order(self):
        self.store.create_feature("Draft one")
        running = self.store.create_feature("Running one")
        self.store.update_feature(running["id"], status="running")
        grouped = self.store.features_by_status()
        self.assertEqual(list(grouped), list(FEATURE_STATUSES))
        self.assertEqual([f["id"] for f in grouped["draft"]],
                         [self.store.list_features()[0]["id"]])
        self.assertEqual([f["id"] for f in grouped["running"]],
                         [running["id"]])

    # -- status transitions and history ---------------------------------------

    def test_status_change_records_history(self):
        feature = self.store.create_feature("Flow")
        self.store.update_feature(feature["id"], status="running")
        self.store.update_feature(feature["id"], status="complete")
        history = self.store.feature_history(feature["id"])
        self.assertEqual([(h["from_column"], h["to_column"], h["reason"])
                          for h in history],
                         [(None, "draft", "create"),
                          ("draft", "running", "status"),
                          ("running", "complete", "status")])

    def test_text_update_does_not_record_history(self):
        feature = self.store.create_feature("Flow")
        self.store.update_feature(feature["id"], title="Renamed")
        history = self.store.feature_history(feature["id"])
        self.assertEqual([h["reason"] for h in history], ["create"])

    def test_feature_history_of_unknown_feature_is_empty(self):
        self.assertEqual(self.store.feature_history("nope"), [])

    # -- card scoping ----------------------------------------------------------

    def test_create_card_with_feature_id(self):
        feature = self.store.create_feature("Flow")
        card = self.store.create_card("Card", feature_id=feature["id"])
        self.assertEqual(card["feature_id"], feature["id"])

    def test_create_card_with_unknown_feature_raises(self):
        with self.assertRaises(FeatureNotFoundError):
            self.store.create_card("Card", feature_id="nope")

    def test_create_card_without_feature_id_raises(self):
        with self.assertRaises(ValueError):
            self.store.create_card("Card")
        with self.assertRaises(ValueError):
            self.store.create_card("Card", feature_id="")
        with self.assertRaises(ValueError):
            self.store.create_card("Card", feature_id="   ")

    def test_set_card_feature_scopes(self):
        feature = self.store.create_feature("Flow")
        card = self.store.create_card("Card",
                                      feature_id=feature["id"])
        scoped = self.store.set_card_feature(card["id"], feature["id"])
        self.assertEqual(scoped["feature_id"], feature["id"])

    def test_set_card_feature_none_raises(self):
        """Unscoping is gone: a card cannot lose its feature parent."""
        feature = self.store.create_feature("Flow")
        card = self.store.create_card("Card", feature_id=feature["id"])
        with self.assertRaises(ValueError):
            self.store.set_card_feature(card["id"], None)
        # The card keeps its scoping after the refused call.
        self.assertEqual(self.store.get_card(card["id"])["feature_id"],
                         feature["id"])

    def test_set_card_feature_unknown_ids_raise(self):
        feature = self.store.create_feature("Flow")
        card = self.store.create_card("Card", feature_id=feature["id"])
        with self.assertRaises(FeatureNotFoundError):
            self.store.set_card_feature(card["id"], "nope")
        with self.assertRaises(CardNotFoundError):
            self.store.set_card_feature("nope", feature["id"])

    def test_cards_for_feature_is_in_board_order(self):
        feature = self.store.create_feature("Flow")
        a = self.store.create_card("A", column="todo", position=2.0,
                                   feature_id=feature["id"])
        b = self.store.create_card("B", column="backlog", position=1.0,
                                   feature_id=feature["id"])
        other_feature = self.store.create_feature("Other")
        other = self.store.create_card("Other",
                                       feature_id=other_feature["id"])
        cards = self.store.cards_for_feature(feature["id"])
        self.assertEqual([c["id"] for c in cards], [b["id"], a["id"]])
        self.assertNotIn(other["id"], [c["id"] for c in cards])

    def test_cards_for_unknown_feature_is_empty(self):
        self.assertEqual(self.store.cards_for_feature("nope"), [])

    # -- rollup -----------------------------------------------------------------

    def test_feature_rollup_counts_per_column(self):
        feature = self.store.create_feature("Flow")
        self.store.create_card("A", column="todo", feature_id=feature["id"])
        self.store.create_card("B", column="todo", feature_id=feature["id"])
        done = self.store.create_card("C", column="done",
                                      feature_id=feature["id"])
        other_feature = self.store.create_feature("Other")
        self.store.create_card("D", feature_id=other_feature["id"])
        rollup = self.store.feature_rollup(feature["id"])
        self.assertEqual(rollup["backlog"], 0)
        self.assertEqual(rollup["todo"], 2)
        self.assertEqual(rollup["done"], 1)
        self.assertEqual(rollup["total"], 3)
        self.assertEqual(rollup["needs_attention"], 0)
        self.store.update_feature(feature["id"], needs_attention=1)
        self.assertEqual(self.store.feature_rollup(feature["id"])
                         ["needs_attention"], 1)
        self.assertEqual(done["column"], "done")

    def test_feature_rollup_of_unknown_feature_raises(self):
        with self.assertRaises(FeatureNotFoundError):
            self.store.feature_rollup("nope")

    # -- deletion policy (decision 14) ------------------------------------------

    def test_delete_feature_cascades_non_done_cards(self):
        feature = self.store.create_feature("Flow")
        card = self.store.create_card("Card", feature_id=feature["id"])
        path = card["goal_db"]
        self.store.delete_feature(feature["id"])
        self.assertEqual(self.store.list_features(), [])
        with self.assertRaises(CardNotFoundError):
            self.store.get_card(card["id"])
        self.assertFalse(os.path.isfile(path))

    def test_delete_feature_keeps_done_cards(self):
        feature = self.store.create_feature("Flow")
        done = self.store.create_card("Done", column="done",
                                      feature_id=feature["id"])
        self.store.delete_feature(feature["id"])
        kept = self.store.get_card(done["id"])
        self.assertEqual(kept["title"], "Done")
        self.assertIsNone(kept["feature_id"])  # feature row is gone
        # The done card's history survives (append-only log).
        self.assertTrue(self.store.card_history(done["id"]))

    def test_delete_feature_stops_running_card_first(self):
        """A wip child card triggers the stop hook before deletion."""
        calls = []
        store = BoardStore(self.board_path, stop_hook=lambda: calls.append(1),
                              journal_mode="OFF")
        feature = store.create_feature("Flow")
        running = store.create_card("Running", column="wip",
                                    feature_id=feature["id"])
        done = store.create_card("Done", column="done",
                                 feature_id=feature["id"])
        store.delete_feature(feature["id"])
        self.assertEqual(calls, [1])  # the stop hook fired exactly once
        with self.assertRaises(CardNotFoundError):
            store.get_card(running["id"])
        self.assertEqual(store.get_card(done["id"])["title"], "Done")

    def test_delete_feature_without_running_card_does_not_stop(self):
        calls = []
        store = BoardStore(self.board_path, stop_hook=lambda: calls.append(1),
                              journal_mode="OFF")
        feature = store.create_feature("Flow")
        store.create_card("Card", column="todo", feature_id=feature["id"])
        store.delete_feature(feature["id"])
        self.assertEqual(calls, [])

    def test_delete_feature_keeps_its_history_rows(self):
        feature = self.store.create_feature("Flow")
        self.store.update_feature(feature["id"], status="running")
        self.store.delete_feature(feature["id"])
        # card_history is append-only and survives deletion by design.
        self.assertEqual(len(self.store.feature_history(feature["id"])), 2)

    def test_delete_unknown_feature_raises(self):
        with self.assertRaises(FeatureNotFoundError):
            self.store.delete_feature("nope")

    # -- worktree-created history rows ---------------------------------------

    def test_record_feature_worktree_history_appends_detail_row(self):
        feature = self.store.create_feature("Flow")
        self.store.record_feature_worktree_history(
            feature["id"],
            {"branch": "feature/flow", "worktree_path": "/wt/feature/flow"})
        history = self.store.feature_history(feature["id"])
        self.assertEqual(len(history), 2)  # the create row plus this one
        row = history[-1]
        self.assertEqual(row["reason"], "worktree_created")
        # A creation episode is not a status move: the row's from/to
        # columns hold the feature's current status.
        self.assertEqual(row["from_column"], "draft")
        self.assertEqual(row["to_column"], "draft")
        self.assertEqual(json.loads(row["detail"]),
                         {"branch": "feature/flow",
                          "worktree_path": "/wt/feature/flow"})

    def test_worktree_history_rows_accumulate_per_episode(self):
        feature = self.store.create_feature("Flow")
        self.store.record_feature_worktree_history(
            feature["id"], {"branch": "feature/flow",
                            "worktree_path": "/wt/one"}, when=100.0)
        self.store.record_feature_worktree_history(
            feature["id"], {"branch": "feature/flow",
                            "worktree_path": "/wt/two"}, when=200.0)
        rows = [h for h in self.store.feature_history(feature["id"])
                if h["reason"] == "worktree_created"]
        self.assertEqual([json.loads(h["detail"])["worktree_path"]
                          for h in rows],
                         ["/wt/one", "/wt/two"])
        self.assertEqual([h["created"] for h in rows], [100.0, 200.0])

    def test_worktree_history_of_unknown_feature_raises(self):
        with self.assertRaises(FeatureNotFoundError):
            self.store.record_feature_worktree_history(
                "nope", {"branch": "b", "worktree_path": "/p"})

    def test_status_history_rows_carry_null_detail(self):
        feature = self.store.create_feature("Flow")
        self.store.update_feature(feature["id"], status="running")
        for row in self.store.feature_history(feature["id"]):
            self.assertIsNone(row["detail"])

    def test_history_fields_include_detail(self):
        from board._common import _HISTORY_FIELDS
        self.assertIn("detail", _HISTORY_FIELDS)


if __name__ == "__main__":
    unittest.main()
