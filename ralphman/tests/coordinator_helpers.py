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

import board_migrations  # noqa: E402,F401  (registers the schemas)
import coordinator as coordinator_module  # noqa: E402
from scheduler import Scheduler  # noqa: E402,F401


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
import events_log as _top_events_log  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from db_template import BoardTemplateMixin  # noqa: E402
from waiting import poll_until  # noqa: E402
from coordinator import Coordinator  # noqa: E402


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
        # removal database would hold a stranded row.
        if status in ("draft", "running", "complete", "attention"):
            return self.store.create_feature(title, status=status,
                                             position=position)
        feature = self.store.create_feature(title, position=position)
        return self.store.rewrite_feature_status(feature["id"], status)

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
