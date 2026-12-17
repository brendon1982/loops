#!/usr/bin/env python3
"""Feature search-index and pipeline-indexing tests for the Kanban
board storage abstraction (ralphman/board package).

Split out of the former ``test_board.py`` (goal: split by feature).

Run with:  python -m unittest ralphman.tests.test_board_feature_search -v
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
from board import BoardStore  # noqa: E402


def _fid(store):
    """Create a feature and return its id (every card needs a parent)."""
    return store.create_feature("Feature")["id"]



class FeatureSearchIndexTest(BoardTemplateMixin, unittest.TestCase):
    """Feature FTS rows and pipeline (errors/proposals) indexing."""

    def _index_rows(self, feature_id=None):
        """Return the card_search rows, optionally for one feature."""
        conn = inspect_connect(self.board_path)
        try:
            if feature_id is None:
                rows = conn.execute(
                    "SELECT card_id, source, text FROM card_search "
                    "ORDER BY card_id, source").fetchall()
            else:
                rows = conn.execute(
                    "SELECT card_id, source, text FROM card_search "
                    "WHERE card_id = ? ORDER BY source",
                    (feature_id,)).fetchall()
        finally:
            conn.close()
        return rows

    def _match(self, query):
        """Return the card_search rows matching an FTS5 query."""
        # row_factory=False: the caller compares plain tuples.
        conn = inspect_connect(self.board_path, row_factory=False)
        try:
            return conn.execute(
                "SELECT card_id, source FROM card_search "
                "WHERE card_search MATCH ? ORDER BY card_id", (query,)
            ).fetchall()
        finally:
            conn.close()

    def test_delete_feature_removes_its_index_rows(self):
        feature = self.store.create_feature("Flow", description="gone soon")
        self.store.delete_feature(feature["id"])
        self.assertEqual(self._index_rows(feature["id"]), [])

    # -- search index (FTS) ------------------------------------------------------

    def test_create_feature_indexes_feature_row(self):
        feature = self.store.create_feature("Alpha", description="about alpha")
        rows = self._index_rows(feature["id"])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][1], "feature")
        self.assertIn("Alpha", rows[0][2])
        self.assertIn("about alpha", rows[0][2])

    def test_update_feature_refreshes_index(self):
        feature = self.store.create_feature("Alpha", description="old text")
        self.store.update_feature(feature["id"], title="Beta",
                                  description="new text")
        rows = self._index_rows(feature["id"])
        self.assertEqual(len(rows), 1)
        self.assertIn("Beta", rows[0][2])
        self.assertIn("new text", rows[0][2])
        self.assertNotIn("Alpha", rows[0][2])

    def test_features_are_found_by_fts_match(self):
        feature = self.store.create_feature("Scheduler overhaul",
                                            description="queue behaviour")
        hits = self._match("scheduler")
        self.assertIn((feature["id"], "feature"), hits)

    def test_refresh_feature_search_of_unknown_feature_is_noop(self):
        self.store.refresh_feature_search("nope")  # must not raise

    def test_rebuild_search_index_includes_features(self):
        # Three feature rows: "Alpha", the card's parent feature (every
        # card is feature-scoped), and the card itself.
        feature = self.store.create_feature("Alpha", description="a")
        self.store.create_card("Beta", feature_id=_fid(self.store))
        count = self.store.rebuild_search_index()
        self.assertEqual(count, 3)
        self.assertEqual(len(self._index_rows()), 3)
        self.assertIn((feature["id"], "feature"), self._match("alpha"))

    def test_bootstrap_rebuilds_empty_index_with_existing_features(self):
        """A store built over a pre-existing (unindexed) board rebuilds."""
        self.store.create_feature("Alpha", description="bootstrapped")
        conn = inspect_connect(self.board_path)
        try:
            conn.execute("DELETE FROM card_search")
            conn.commit()
        finally:
            conn.close()
        BoardStore(self.board_path, journal_mode="OFF")
        conn = inspect_connect(self.board_path)
        try:
            count = conn.execute(
                "SELECT COUNT(*) FROM card_search").fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(count, 1)

    # -- pipeline indexing ---------------------------------------------------

    def _seed_pipeline(self, feature, *, error=None, proposal=None):
        """Seed a run (+ optional failed step and proposal) for feature.

        The pipeline storage methods are gone with the execution
        engine, but the tables and the search indexing survive
        (historical rows stay searchable); the seed writes them
        directly.
        """
        with self.store._board() as conn:
            cur = conn.execute(
                "INSERT INTO pipeline_runs (feature_id, round, status, "
                "started) VALUES (?, 1, 'complete', 1.0)",
                (feature["id"],))
            run_id = cur.lastrowid
            cur = conn.execute(
                "INSERT INTO pipeline_steps (run_id, name, system_prompt, "
                "status, started) VALUES (?, 'review', 'prompt', ?, 1.0)",
                (run_id, "failed" if error is not None else "complete"))
            if error is not None:
                conn.execute(
                    "UPDATE pipeline_steps SET error = ? WHERE id = ?",
                    (error, cur.lastrowid))
            if proposal is not None:
                title, body = proposal
                conn.execute(
                    "INSERT INTO goal_proposals (feature_id, run_id, "
                    "title, body) VALUES (?, ?, ?, ?)",
                    (feature["id"], run_id, title, body))
        return run_id

    def test_pipeline_step_error_is_indexed_after_refresh(self):
        feature = self.store.create_feature("Flow")
        self._seed_pipeline(feature, error="the review round exploded")
        self.store.refresh_feature_search(feature["id"])
        rows = self._index_rows(feature["id"])
        self.assertEqual([r[1] for r in rows], ["feature", "pipeline"])
        pipeline_row = [r for r in rows if r[1] == "pipeline"][0]
        self.assertIn("the review round exploded", pipeline_row[2])

    def test_proposal_title_and_body_are_indexed(self):
        feature = self.store.create_feature("Flow")
        self._seed_pipeline(feature, proposal=("Split the parser",
                                               "the parser grew a tail"))
        self.store.refresh_feature_search(feature["id"])
        rows = [r for r in self._index_rows(feature["id"])
                if r[1] == "pipeline"]
        self.assertEqual(len(rows), 1)
        self.assertIn("Split the parser", rows[0][2])
        self.assertIn("the parser grew a tail", rows[0][2])

    def test_pipeline_without_errors_or_proposals_is_not_indexed(self):
        feature = self.store.create_feature("Flow")
        self._seed_pipeline(feature)  # successful step, no proposal
        self.store.refresh_feature_search(feature["id"])
        rows = self._index_rows(feature["id"])
        self.assertEqual([r[1] for r in rows], ["feature"])

    def test_pipeline_errors_are_found_by_fts_match(self):
        feature = self.store.create_feature("Flow")
        self._seed_pipeline(feature, error="wibbly failure")
        self.store.refresh_feature_search(feature["id"])
        self.assertIn((feature["id"], "pipeline"), self._match("wibbly"))

    def test_refresh_feature_search_replaces_stale_pipeline_row(self):
        feature = self.store.create_feature("Flow")
        self._seed_pipeline(feature, error="old failure")
        self.store.refresh_feature_search(feature["id"])
        # A later edit refreshes the row; the old error text is gone.
        self.store.update_feature(feature["id"], description="tweaked")
        rows = [r for r in self._index_rows(feature["id"])
                if r[1] == "pipeline"]
        self.assertEqual(len(rows), 1)
        self.assertIn("old failure", rows[0][2])
        self.assertNotIn("tweaked", rows[0][2])  # feature text is separate

    def test_delete_feature_removes_pipeline_index_rows(self):
        feature = self.store.create_feature("Flow")
        self._seed_pipeline(feature, error="doomed failure")
        self.store.refresh_feature_search(feature["id"])
        self.store.delete_feature(feature["id"])
        self.assertEqual(self._index_rows(feature["id"]), [])

    def test_rebuild_search_index_includes_pipeline_rows(self):
        feature = self.store.create_feature("Flow")
        self._seed_pipeline(feature, error="rebuilt failure")
        count = self.store.rebuild_search_index()
        self.assertEqual(count, 2)  # feature row + pipeline row
        self.assertIn((feature["id"], "pipeline"), self._match("rebuilt"))


if __name__ == "__main__":
    unittest.main()
