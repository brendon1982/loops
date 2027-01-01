#!/usr/bin/env python3
"""Shared helpers for the coordinator test modules.

Split out of the former ``test_coordinator.py`` (goal: split by area).
The board store is a real ``BoardStore`` in a temp dir.
"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "migrations"))

try:
    from ralphman import migrations
except ImportError:  # running with ralphman/ itself on sys.path
    import migrations

from ralphman.migrations import board_migrations  # noqa: E402,F401  (registers the schemas)
import ralphman.coordinator as coordinator_module  # noqa: E402
coordinator = coordinator_module  # noqa: F811  # noqa: E402
from ralphman.scheduler import Scheduler  # noqa: E402,F401

class FakeResult:
    """Stand-in for ralphman.loop.engine.LoopResult."""

    def __init__(self, status: str, error: str = ""):
        self.status = status
        self.error = error
        self.iterations = 1
        self.final = ""
# The coordinator imports the package-qualified ``ralphman.events_log``
# (its try-branch succeeds whenever the parent dir is importable), so
# the top-level ``events_log`` and the coordinator's module can be two
# distinct module objects with separate ``_default_log`` globals.
# The test base must set the default on every module object that
# production code can bind.
events_log = coordinator_module.events_log  # noqa: E402
_pkg_events_log = sys.modules.get("ralphman.events_log")  # noqa: E402
# ``board_api._common`` does a plain ``import events_log`` and always
# binds the *top-level* module object — the one whose lazily-created
# default log points at the real ``ralphman/data/board.db``. Set the
# default on it too, or any board_api publish made from these tests
# leaks a durable row into the real database.
import ralphman.events_log as _top_events_log  # noqa: E402
events_log = _top_events_log  # noqa: F811  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from db_template import BoardTemplateMixin  # noqa: E402
from waiting import poll_until  # noqa: E402
from ralphman.coordinator import Coordinator  # noqa: E402

class CoordinatorTestBase(BoardTemplateMixin, unittest.TestCase):
    template_journal_mode = None

    def setUp(self):
        super().setUp()
        # Point the durable event log at this test's board db so any
        # publish made during the test writes durable rows into the
        # throwaway database instead of the real data/board.db.
        self.log = events_log.EventLog(self.board_path)
        events_log.set_default_log(self.log)
        # The package-qualified twin module and the top-level object
        # are distinct module objects with separate ``_default_log``
        # globals; set the default on every one.
        if _pkg_events_log is not None:
            _pkg_events_log.set_default_log(self.log)
        _top_events_log.set_default_log(self.log)
        self.coordinator = Coordinator(
            self.store,
            board_path=self.board_path,
            workspace=self.tmpdir,
            refresh_interval=0.02,
        )

    def tearDown(self):
        events_log.set_default_log(None)
        if _pkg_events_log is not None:
            _pkg_events_log.set_default_log(None)
        _top_events_log.set_default_log(None)
        self.coordinator.stop()
        super().tearDown()

    # -- helpers -----------------------------------------------------------

    def make_feature(self, title="Feature", status="running",
                     position=None) -> dict:
        # A retired status (e.g. ``reviewing``) cannot be created
        # through the validating path; seed it as ``running`` and
        # rewrite via the recovery escape hatch, the way a pre-
        # removal database would hold a stranded row. Statuses the
        # current schema CHECK also rejects (e.g. ``attention``,
        # retired from the CHECK by migration 29) cannot go through
        # ``rewrite_feature_status`` at all — seed them with the
        # CHECK bypass below.
        if status in ("draft", "running", "complete", "archived"):
            return self.store.create_feature(title, status=status,
                                             position=position)
        if not self._status_passes_check(status):
            return self._seed_stranded_feature(title, status, position)
        feature = self.store.create_feature(title, position=position)
        return self.store.rewrite_feature_status(feature["id"], status)

    @staticmethod
    def _status_passes_check(status: str) -> bool:
        # True while the schema CHECK (current shipped vocabulary) is
        # satisfied by ``status``.
        return status in ("draft", "running", "reviewing",
                          "complete", "archived")

    def _seed_stranded_feature(self, title: str, status: str,
                               position=None) -> dict:
        # Seed a stranded row whose status the current CHECK rejects,
        # the way a database built before the status was retired from
        # the CHECK would hold it: swap in a ``features`` table whose
        # CHECK omits the status. Test-only seam — production code
        # never writes a status the CHECK rejects (that is the whole
        # point).
        import time as _time
        feature_id = "feature-%s" % _time.time_ns()
        now = _time.time()
        with self.store._board() as conn:
            conn.execute("DROP TABLE features")
            conn.execute(
                "CREATE TABLE features ("
                "id TEXT PRIMARY KEY, title TEXT NOT NULL,"
                " description TEXT NOT NULL DEFAULT '',"
                " status TEXT NOT NULL DEFAULT 'draft',"
                " position REAL NOT NULL,"
                " needs_attention INTEGER NOT NULL DEFAULT 0,"
                " worktree_path TEXT, created REAL NOT NULL,"
                " updated REAL NOT NULL, branch TEXT, base_sha TEXT)")
            position = now if position is None else position
            conn.execute(
                "INSERT INTO features (id, title, description, status,"
                " position, needs_attention, worktree_path, created,"
                " updated, branch, base_sha)"
                " VALUES (?, ?, '', ?, ?, 0, NULL, ?, ?, NULL, NULL)",
                (feature_id, title, status, position, now, now))
            # A status-transition history row, the way the validating
            # create path records it.
            conn.execute(
                "INSERT INTO card_history (card_id, from_column,"
                " to_column, reason, created)"
                " VALUES (?, NULL, ?, 'create', ?)",
                (feature_id, status, now))
        return self.store.get_feature(feature_id)

    def make_card(self, feature_id=None, title="Card",
                  column="todo") -> dict:
        # Every card must be scoped to a feature; when the caller does
        # not supply one, create a fresh ``running`` feature so the
        # card is eligible by default.
        if not feature_id:
            feature_id = self.make_feature(status="running")["id"]
        return self.store.create_card(title, column=column,
                                      feature_id=feature_id)

    def wait_for(self, predicate, timeout: float = 5.0) -> bool:
        return poll_until(predicate, timeout)

    def start_coordinator(self):
        self.coordinator.start()
        self.assertTrue(self.wait_for(lambda: self.coordinator.is_running))
