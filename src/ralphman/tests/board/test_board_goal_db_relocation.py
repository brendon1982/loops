#!/usr/bin/env python3
"""Relocation tests for ``cards.goal_db`` resolution.

The stored ``cards.goal_db`` column holds an absolute path written
wherever the data dir happened to be when the card was created. When
the data directory is moved (board.db and its ``goals/`` folder travel
together), those stored paths go stale. The invariant under test:
after ``paths.configure(data_dir=<new location>)`` the canonical path
derived from the card id wins over the stale hint, so every card's
goal DB still resolves — with the stored column kept only as a hint.

Run with:  python -m unittest ralphman.tests.board.test_board_goal_db_relocation -v
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from tools.support.test_db import inspect_connect  # noqa: E402

import ralphman.events_log  # noqa: E402
events_log = ralphman.events_log  # noqa: F811
import ralphman.paths  # noqa: E402
paths = ralphman.paths  # noqa: F811

try:
    from ralphman import migrations
except ImportError:  # running with ralphman/ itself on sys.path
    import migrations

from ralphman.migrations import board_migrations  # noqa: E402,F401  (registers the schemas)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from paths_snapshot import (  # noqa: E402
    restore_paths,
    snapshot_paths,
)
# Import the board package through the ralphman package: the server-mode
# twin (bare ``board``) would load a second copy of the package (and of
# ``_common``), whose ``goal_db_path`` could consult a ``paths`` copy
# the test never configured.
try:
    from ralphman import board as board_module
except ImportError:  # running with ralphman/ itself on sys.path
    import ralphman.board as board_module
from ralphman.board_api import goal_db as goal_db_api  # noqa: E402
BoardStore = board_module.BoardStore
goal_db_path = board_module.goal_db_path
resolve_goal_db = board_module.resolve_goal_db


class GoalDbRelocationTest(unittest.TestCase):
    """``paths.configure()`` and direct ``BoardStore`` construction are
    the subject under test (relocation semantics), so this module
    deliberately runs without the DB-template harnesses — hence the
    guardrail allowlist entry."""

    def setUp(self):
        self._paths_saved = snapshot_paths()
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-goal-reloc-")
        # Point the durable event log at a throwaway board db so the
        # store's card_created publishes never touch the real data dir.
        events_log.set_default_log(events_log.EventLog(
            os.path.join(self.tmpdir, "events-log.db"), journal_mode="OFF"))

    def tearDown(self):
        events_log.set_default_log(None)
        restore_paths(self._paths_saved)
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    # -- helpers -----------------------------------------------------------

    def _build_old_data_dir(self):
        """Create a data dir the way production would have: absolute
        ``goal_db`` rows written when the data dir was here.

        Returns ``(old_dir, stored_hints)`` where ``stored_hints`` maps
        card id -> the absolute path stored in ``cards.goal_db`` at the
        old location.
        """
        old_dir = os.path.join(self.tmpdir, "olddata")
        goals_dir = os.path.join(old_dir, "goals")
        store = BoardStore(os.path.join(old_dir, "board.db"),
                           directory=goals_dir, journal_mode="OFF")
        feature_id = store.create_feature("Feature")["id"]
        stored_hints = {}
        for title in ("First", "Second"):
            card = store.create_card(title, feature_id=feature_id)
            stored_hints[card["id"]] = card["goal_db"]
            # Pre-fill the goal DB with content a relocated reader
            # can prove it actually reached.
            conn = inspect_connect(card["goal_db"])
            try:
                conn.execute(
                    "INSERT OR REPLACE INTO goal (id, title, body) "
                    "VALUES (1, ?, ?)", (title, "body of " + title))
                conn.execute(
                    "INSERT INTO events (iteration, kind, step, "
                    "payload, created) VALUES (?, ?, ?, ?, ?)",
                    (1, "step", 1, json.dumps({"card": title}), 0.0))
                conn.commit()
            finally:
                conn.close()
        # The stored rows are absolute paths under the old data dir;
        # assert that premise so the relocation test is meaningful.
        for hint in stored_hints.values():
            self.assertTrue(os.path.isfile(hint), hint)
        return old_dir, stored_hints

    def _relocate(self, old_dir):
        """Copy the data dir to a new location and configure it.

        The old dir is removed after the copy: a real relocation moves
        the files, so the stale absolute hints no longer resolve at all
        — the strongest form of the precondition. Returns
        ``(new_dir, board_db)``.
        """
        new_dir = os.path.join(self.tmpdir, "newdata")
        shutil.copytree(old_dir, new_dir)
        shutil.rmtree(old_dir)
        board_db = os.path.join(new_dir, "board.db")
        paths.configure(root=self.tmpdir, data_dir=new_dir,
                        journal_mode="OFF")
        return new_dir, board_db

    def _stored_rows(self, board_db):
        """Read every card row's (id, goal_db) straight from board.db."""
        conn = inspect_connect(board_db)
        try:
            rows = conn.execute(
                "SELECT id, goal_db FROM cards ORDER BY created").fetchall()
        finally:
            conn.close()
        return [(row["id"], row["goal_db"]) for row in rows]

    # -- tests --------------------------------------------------------------

    def test_stale_absolute_hints_resolve_to_new_location(self):
        """Relocated data dir: the canonical path derived from the card
        id wins over the stale absolute hint stored in ``cards.goal_db``.
        """
        old_dir, stored_hints = self._build_old_data_dir()
        self._relocate(old_dir)

        self.assertEqual(paths.DATA_DIR, os.path.abspath(
            os.path.join(self.tmpdir, "newdata")))
        rows = self._stored_rows(paths.BOARD_DB_FILE)
        self.assertTrue(rows, "expected card rows in the copied board.db")
        for card_id, hint in rows:
            self.assertEqual(hint, stored_hints[card_id],
                             "relocation must not rewrite stored rows")
            # Sanity: the hint differs from the canonical path, and the
            # old-location file is no longer reachable from the new
            # data dir's point of view.
            self.assertNotEqual(hint, goal_db_path(card_id))
            self.assertFalse(os.path.isfile(hint),
                             "old-location file should be gone")
            resolved = resolve_goal_db(hint, card_id)
            canonical = goal_db_path(card_id)
            self.assertEqual(resolved, canonical)
            self.assertTrue(os.path.isfile(resolved), resolved)

    def test_readers_reach_goal_content_after_relocation(self):
        """End-to-end: the board API's goal readers (which resolve
        through ``resolve_goal_db``) still reach the moved goal DBs.
        """
        old_dir, _stored_hints = self._build_old_data_dir()
        _new_dir, board_db = self._relocate(old_dir)

        store = paths.get_board_store()
        cards = store.list_cards()
        self.assertTrue(cards)
        for card in cards:
            # The stored hint is stale (absolute, old location); the
            # reader must resolve past it.
            self.assertNotEqual(
                os.path.abspath(card["goal_db"]),
                os.path.abspath(goal_db_path(card["id"])))
            goal = goal_db_api._read_goal_text(resolve_goal_db(
                card.get("goal_db"), card["id"]))
            self.assertEqual(goal["body"], "body of " + card["title"])
            events = goal_db_api._read_goal_events(card["id"])
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0]["payload"],
                             {"card": card["title"]})
        # ``_read_goal_events`` resolves through the store itself; the
        # assertion above proves it because the stale hint points at
        # the old location while ``paths`` now targets the new one.
        self.assertTrue(os.path.isfile(board_db))

    def test_live_hint_is_left_unchanged(self):
        """A hint that still exists is returned as-is: resolution only
        kicks in when the stored path is stale.
        """
        old_dir, stored_hints = self._build_old_data_dir()
        self._relocate(old_dir)
        for card_id in stored_hints:
            canonical = goal_db_path(card_id)
            self.assertEqual(resolve_goal_db(canonical, card_id), canonical)


if __name__ == "__main__":
    unittest.main()
