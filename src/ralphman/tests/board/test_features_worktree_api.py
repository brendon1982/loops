#!/usr/bin/env python3
"""Unit tests for the feature worktree-removal endpoint.

POST /api/board/features/<id>/worktree/remove — the EXPLICIT removal
path for a feature's git worktree (never automatic on feature status
changes: the merge agent may not have run, and auto-removal would
destroy unmerged commits).

Mirrors the ``test_features_api.py`` harness: a real ThreadingHTTPServer
on an ephemeral port with ``paths.configure()`` pointed at a temp dir.
The coordinator is injected as a fake onto ``paths.coordinator`` (the
routes resolve it through ``paths`` at request time), so no real git or
coordinator machinery runs here.

Cohesive split of ``test_features_api.py``: the worktree-removal area
gets its own module (the per-area test split precedent of
``test_board_api_*.py``).

Run with:  python -m unittest ralphman.tests.board.test_features_worktree_api -v
"""

import json
import os
import shutil
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

sys_path_hack = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..")
import sys
sys.path.insert(0, sys_path_hack)
sys.path.insert(0, os.path.join(sys_path_hack, "migrations"))

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import ralphman.events_log  # noqa: E402
events_log = ralphman.events_log  # noqa: F811
import ralphman.paths  # noqa: E402
paths = ralphman.paths  # noqa: F811
import ralphman.server  # noqa: E402
server = ralphman.server  # noqa: F811

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from db_template import PathsTemplateMixin  # noqa: E402

# Canonical snapshot list: every mutable ``paths`` attribute (see
# ``paths_snapshot.py``).
from paths_snapshot import PATH_ATTRS as _PATH_ATTRS  # noqa: E402
#: A syntactically valid but nonexistent feature id (32 hex chars).
UNKNOWN_ID = "0123456789abcdef0123456789abcdef"

TEST_POLL_INTERVAL = 0.01


def _request(url, method="GET", body=None):
    """Perform an HTTP request; returns (status, parsed_json_body)."""
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


class _FakeWorktreeCoordinator:
    """Coordinator stand-in for the worktree-removal endpoint tests.

    Records the ids it was asked to remove and reports an empty
    worktree triple — the endpoint's ``removed`` verdict comes from the
    ``before`` row's ``worktree_path``, not from this return value.
    """

    def __init__(self):
        self.removed_ids = []

    def remove_feature_worktree(self, feature_id):
        self.removed_ids.append(feature_id)
        return {"worktree_path": None, "branch": None, "base_sha": None}


class WorktreeRemovalApiTest(PathsTemplateMixin, unittest.TestCase):
    """POST /api/board/features/<id>/worktree/remove — explicit removal.

    The routes resolve the coordinator through ``paths`` at request
    time, so injecting a fake onto ``paths.coordinator`` is honoured.
    Removal is EXPLICIT only: nothing on the feature-status path
    touches the worktree.
    """

    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0),
                                         server.RalphManHandler)
        cls.base = "http://127.0.0.1:%d" % cls.server.server_address[1]
        cls.thread = threading.Thread(
            target=cls.server.serve_forever,
            kwargs={"poll_interval": TEST_POLL_INTERVAL},
            daemon=True)
        cls.thread.start()
        # Class-level board template for the shared harness (see
        # ``db_template.PathsTemplateMixin``); must run before any test.
        super().setUpClass()

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    def setUp(self):
        super().setUp()
        self.tmpdir = tempfile.mkdtemp()
        self._orig = {name: getattr(paths, name) for name in _PATH_ATTRS}
        self.configure_paths(paths, root=self.tmpdir,
                             data_dir=os.path.join(self.tmpdir, "data"))
        events_log.set_default_log(events_log.EventLog(
            paths.BOARD_DB_FILE, journal_mode="OFF"))
        self.fake_coordinator = _FakeWorktreeCoordinator()
        paths.coordinator = self.fake_coordinator

    def tearDown(self):
        events_log.set_default_log(None)
        for name, value in self._orig.items():
            setattr(paths, name, value)
        if paths.chat_store is not None:
            paths.chat_store.close()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _create_feature(self, title="Feature"):
        status, body = _request(self.base + "/api/board/features", "POST",
                                {"title": title})
        self.assertEqual(status, 201, body)
        return body

    def test_remove_worktree_for_feature_with_worktree_is_200(self):
        feature = self._create_feature()
        store = paths.get_board_store()
        store.update_feature(feature["id"], worktree_path="C:/x/worktree")
        status, body = _request(
            self.base + "/api/board/features/%s/worktree/remove" % feature["id"],
            "POST")
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertEqual(body["message"], "Worktree removed.")
        self.assertEqual(self.fake_coordinator.removed_ids, [feature["id"]])

    def test_remove_worktree_for_feature_without_worktree_is_noop(self):
        feature = self._create_feature()
        status, body = _request(
            self.base + "/api/board/features/%s/worktree/remove" % feature["id"],
            "POST")
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertEqual(body["message"], "Feature has no worktree.")
        self.assertEqual(self.fake_coordinator.removed_ids, [feature["id"]])

    def test_remove_worktree_unknown_is_404(self):
        status, _ = _request(
            self.base + "/api/board/features/%s/worktree/remove" % UNKNOWN_ID,
            "POST")
        self.assertEqual(status, 404)


if __name__ == "__main__":
    unittest.main()
