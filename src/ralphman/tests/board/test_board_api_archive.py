#!/usr/bin/env python3
"""Feature-archive endpoint tests for the board API: the archive /
unarchive mutations (``POST /api/board/features/<id>/archive`` and
``.../unarchive``) and the paged archived listing
(``GET /api/board/features/archived``), including the durable event
rows each mutation publishes and the route's paging validation.

The shared HTTP harness lives in ``board_api_helpers.py``.

Run with:  python -m unittest ralphman.tests.board.test_board_api_archive -v
"""

import unittest
from urllib.parse import quote

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# The tree root hosts the shared helper modules; the per-file
# discover run only puts this subfolder on sys.path.
from board_api_helpers import (  # noqa: F401
    BoardApiTestCase,
    UNKNOWN_ID,
    _request,
)

# ``board_api_helpers`` puts the ralphman package on sys.path; import
# the runtime modules after it so the plain-name imports resolve.
import ralphman.events_log  # noqa: E402
events_log = ralphman.events_log  # noqa: F811
import ralphman.paths  # noqa: E402
paths = ralphman.paths  # noqa: F811


class BoardApiArchiveTest(BoardApiTestCase):
    def _durable_rows(self):
        return events_log.read_events("archive-test", after_seq=0)

    # -- POST .../archive and .../unarchive -----------------------------------

    def test_archive_publishes_typed_events_and_sets_status(self):
        feature = self._create_feature("Flow")
        status, body = _request(
            self.base + "/api/board/features/%s/archive" % feature["id"],
            "POST", {})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["status"], "archived")
        rows = self._durable_rows()
        board = [r for r in rows if r["channel"] == events_log.BOARD_CHANNEL]
        self.assertEqual([r["payload"]["type"] for r in board],
                         ["feature_created", "feature_archived"])
        archived = board[-1]
        self.assertEqual(archived["type"], "feature_archived")
        self.assertEqual(archived["payload"]["featureId"], feature["id"])
        transition = [r for r in rows
                      if r["channel"] == events_log.FEATURE_TRANSITION_TOPIC]
        self.assertEqual([r["payload"]["featureId"] for r in transition][-1],
                         feature["id"])
        self.assertEqual(transition[-1]["payload"]["type"],
                         "feature.transition")

    def test_unarchive_publishes_typed_events_and_restores_draft(self):
        feature = self._create_feature("Flow")
        _request(self.base + "/api/board/features/%s/archive" % feature["id"],
                 "POST", {})
        status, body = _request(
            self.base + "/api/board/features/%s/unarchive" % feature["id"],
            "POST", {})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["status"], "draft")
        rows = self._durable_rows()
        board = [r for r in rows if r["channel"] == events_log.BOARD_CHANNEL]
        self.assertIn("feature_unarchived",
                      [r["payload"]["type"] for r in board])
        unarchived = board[-1]
        self.assertEqual(unarchived["payload"]["featureId"], feature["id"])

    def test_archive_unknown_id_is_404(self):
        status, body = _request(
            self.base + "/api/board/features/%s/archive" % UNKNOWN_ID,
            "POST", {})
        self.assertEqual(status, 404)
        self.assertIn("not found", body["error"].lower())
        status, body = _request(
            self.base + "/api/board/features/%s/unarchive" % UNKNOWN_ID,
            "POST", {})
        self.assertEqual(status, 404)

    def test_archive_refusal_while_in_flight_is_409(self):
        """A feature with a wip child refuses the transition; the route
        maps the store's ValueError to a 409 conflict."""
        feature = self._create_feature("Flow")
        paths.get_board_store().create_card(
            "Loop", column="wip", feature_id=feature["id"])
        status, body = _request(
            self.base + "/api/board/features/%s/archive" % feature["id"],
            "POST", {})
        self.assertEqual(status, 409)
        self.assertIn("Cannot archive", body["error"])

    # -- GET /api/board/features/archived ---------------------------------------

    def test_archived_listing_defaults_echoed(self):
        self._create_feature("Flow")
        status, body = _request(self.base + "/api/board/features/archived")
        self.assertEqual(status, 200)
        self.assertEqual(body["features"], [])
        self.assertEqual(body["limit"], 50)
        self.assertEqual(body["offset"], 0)

    def test_archived_listing_shows_archived_features(self):
        feature = self._create_feature("Flow")
        self._create_feature("Other")
        _request(self.base + "/api/board/features/%s/archive" % feature["id"],
                 "POST", {})
        status, body = _request(self.base + "/api/board/features/archived")
        self.assertEqual(status, 200)
        self.assertEqual([f["title"] for f in body["features"]], ["Flow"])
        self.assertEqual(body["features"][0]["id"], feature["id"])

    def test_archived_listing_paging_params_echoed(self):
        status, body = _request(
            self.base + "/api/board/features/archived?limit=5&offset=10")
        self.assertEqual(status, 200)
        self.assertEqual(body["limit"], 5)
        self.assertEqual(body["offset"], 10)

    def test_archived_listing_negative_params_are_400(self):
        status, body = _request(
            self.base + "/api/board/features/archived?limit=-1")
        self.assertEqual(status, 400)
        status, body = _request(
            self.base + "/api/board/features/archived?offset=-5")
        self.assertEqual(status, 400)

    def test_archived_listing_garbage_params_are_400(self):
        status, body = _request(
            self.base + "/api/board/features/archived?limit=abc")
        self.assertEqual(status, 400)
        self.assertEqual(body["error"], "limit and offset must be integers.")

    def test_archived_listing_title_filter(self):
        keep = self._create_feature("Login flow")
        self._create_feature("Billing export")
        for fid in (keep["id"],):
            _request(self.base + "/api/board/features/%s/archive" % fid,
                     "POST", {})
        status, body = _request(
            self.base + "/api/board/features/archived?title=%s"
            % quote("login"))
        self.assertEqual(status, 200)
        self.assertEqual([f["title"] for f in body["features"]],
                         ["Login flow"])

    def test_live_listing_excludes_archived_features(self):
        """GET /api/board/features is the live-columns source: an
        archived feature must never appear there (it would land in the
        client's draft bucket); it is reachable only through the
        archived listing."""
        live = self._create_feature("Live")
        archived = self._create_feature("Gone")
        _request(self.base + "/api/board/features/%s/archive" % archived["id"],
                 "POST", {})
        status, body = _request(self.base + "/api/board/features")
        self.assertEqual(status, 200)
        self.assertEqual([f["id"] for f in body["features"]], [live["id"]])
        # The archived listing still carries it.
        status, body = _request(self.base + "/api/board/features/archived")
        self.assertEqual([f["id"] for f in body["features"]],
                         [archived["id"]])

    def test_archived_not_parsed_as_feature_id(self):
        """The archived route dispatches before the generic feature-id
        branch: "archived" must never reach id validation (a 404)."""
        status, body = _request(self.base + "/api/board/features/archived")
        self.assertEqual(status, 200)
        self.assertNotIn("archived", str(body.get("error", "")))


if __name__ == "__main__":
    unittest.main()
