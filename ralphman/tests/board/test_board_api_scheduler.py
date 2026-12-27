#!/usr/bin/env python3
"""Scheduler endpoint tests for the board API (the ``/api/scheduler/*``
routes handled in ``server.py``): status/start/stop lifecycle and the
blocked-card report.

Split out of the former ``test_board_api.py`` (goal: split by route
group). The shared HTTP harness lives in ``board_api_helpers.py``.

Run with:  python -m unittest ralphman.tests.board.test_board_api_scheduler -v
"""

import unittest

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# The tree root hosts the shared helper modules; the per-file
# discover run only puts this subfolder on sys.path.
from board_api_helpers import (  # noqa: F401
    BoardApiTestCase,
    _request,
)

# ``board_api_helpers`` puts the ralphman package on sys.path; import
# the runtime modules after it so the plain-name imports resolve.
import paths  # noqa: E402


def _fid(store):
    """Create a feature and return its id (every card needs a parent)."""
    return store.create_feature("Feature")["id"]



class BoardApiSchedulerTest(BoardApiTestCase):

    # -- scheduler endpoints --------------------------------------------------

    def test_scheduler_status_start_stop(self):
        status, body = _request(self.base + "/api/scheduler/status")
        self.assertEqual(status, 200)
        self.assertFalse(body["running"])
        self.assertIsNone(body["currentCardId"])

        status, body = _request(self.base + "/api/scheduler/start", "POST")
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        status, body = _request(self.base + "/api/scheduler/status")
        self.assertTrue(body["running"])

        # Starting twice is a 409.
        status, body = _request(self.base + "/api/scheduler/start", "POST")
        self.assertEqual(status, 409)
        self.assertFalse(body["ok"])

        status, body = _request(self.base + "/api/scheduler/stop", "DELETE")
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        status, body = _request(self.base + "/api/scheduler/status")
        self.assertFalse(body["running"])

        # Stopping when not running is a 409.
        status, body = _request(self.base + "/api/scheduler/stop", "DELETE")
        self.assertEqual(status, 409)
        self.assertFalse(body["ok"])

    def test_scheduler_status_reports_blocked_cards(self):
        store = paths.get_board_store()
        dep = store.create_card("Dependency", column="todo", feature_id=_fid(store))
        dependent = store.create_card("Dependent", column="todo", feature_id=_fid(store))
        store.add_link(dependent["id"], dep["id"], "depends_on")
        status, body = _request(self.base + "/api/scheduler/status")
        self.assertEqual(status, 200)
        self.assertIn("blockedCards", body)
        self.assertEqual([entry["id"] for entry in body["blockedCards"]],
                         [dependent["id"]])
        entry = body["blockedCards"][0]
        self.assertEqual(entry["title"], "Dependent")
        self.assertEqual(entry["blockedBy"],
                         [{"id": dep["id"], "title": "Dependency"}])
        # Once the dependency is done, nothing is blocked.
        store.move_card(dep["id"], "done", reason="user")
        status, body = _request(self.base + "/api/scheduler/status")
        self.assertEqual(body["blockedCards"], [])

    def test_scheduler_status_reports_halted_feature(self):
        store = paths.get_board_store()
        # No feature flagged: nothing halts the queue.
        status, body = _request(self.base + "/api/scheduler/status")
        self.assertEqual(status, 200)
        self.assertIsNone(body["halted"])

        # The needs_attention flag alone halts the queue.
        flagged = store.create_feature("Flagged feature")
        store.set_feature_attention(flagged["id"], True)
        status, body = _request(self.base + "/api/scheduler/status")
        self.assertEqual(status, 200)
        self.assertEqual(body["halted"],
                         {"featureId": flagged["id"],
                          "featureTitle": "Flagged feature"})

        # Clearing the flag lifts the halt.
        store.set_feature_attention(flagged["id"], False)
        status, body = _request(self.base + "/api/scheduler/status")
        self.assertEqual(status, 200)
        self.assertIsNone(body["halted"])

    def test_scheduler_status_halted_by_attention_status(self):
        store = paths.get_board_store()
        # The attention status alone halts the queue (the same
        # predicate as the scheduler's queue_blocked gate).
        flagged = store.create_feature("Stalled feature")
        store.update_feature(flagged["id"], status="attention")
        status, body = _request(self.base + "/api/scheduler/status")
        self.assertEqual(status, 200)
        self.assertEqual(body["halted"],
                         {"featureId": flagged["id"],
                          "featureTitle": "Stalled feature"})

    def test_scheduler_status_halted_picks_lowest_position(self):
        store = paths.get_board_store()
        first = store.create_feature("First flagged")
        second = store.create_feature("Second flagged")
        store.set_feature_attention(second["id"], True)
        store.update_feature(first["id"], status="attention")
        status, body = _request(self.base + "/api/scheduler/status")
        self.assertEqual(status, 200)
        self.assertEqual(body["halted"]["featureId"], first["id"])
        self.assertEqual(body["halted"]["featureTitle"], "First flagged")


if __name__ == "__main__":
    unittest.main()
