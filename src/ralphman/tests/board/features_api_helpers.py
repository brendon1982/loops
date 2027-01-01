#!/usr/bin/env python3
"""Shared harness for the feature-API route-group test modules.

Split out of ``test_features_api.py`` so the modules stay under the
file-size limit: the server lifecycle, the ``paths`` snapshot/restore,
and the request helpers the feature route-group tests share. Mirrors
``board_api_helpers.py`` (the card-route-group harness).

The HTTP handler is exercised through a real ThreadingHTTPServer bound
to an ephemeral port. ``paths.configure()`` points every runtime file
at a temp dir, so the real ``data/`` folder is never touched. The
harness builds its databases through the shared template mixin
(``db_template``), so no per-test re-migration happens.
"""

import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

sys_path_hack = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..")
if sys_path_hack not in sys.path:
    sys.path.insert(0, sys_path_hack)
sys.path.insert(0, os.path.join(sys_path_hack, "migrations"))

import ralphman.events_log  # noqa: E402
events_log = ralphman.events_log  # noqa: F811
import ralphman.paths  # noqa: E402
paths = ralphman.paths  # noqa: F811
import ralphman.server  # noqa: E402
server = ralphman.server  # noqa: F811
import ralphman.scheduler as scheduler_module  # noqa: E402
scheduler = ralphman.scheduler  # noqa: F811

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from db_template import PathsTemplateMixin  # noqa: E402

# Canonical snapshot list: every mutable ``paths`` attribute (see
# ``paths_snapshot.py``).
from paths_snapshot import PATH_ATTRS as _PATH_ATTRS  # noqa: E402
#: ``serve_forever`` poll interval for the test HTTP servers. Kept small
#: so ``shutdown()`` returns promptly; see the ``setUpClass`` comment.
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


class _FakeResult:
    """Stand-in for ralphman.loop.engine.LoopResult in scheduler tests."""

    def __init__(self, status, error=""):
        self.status = status
        self.error = error
        self.iterations = 0
        self.final = ""


class FeaturesApiTestCase(PathsTemplateMixin, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # One HTTP server for the whole class (see ``test_board_api.py``
        # for the full rationale): the handler resolves the board store
        # through ``paths`` at request time, so each test's
        # ``paths.configure()`` is honoured by the shared server.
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
        # ``journal_mode="OFF"`` is the test-only seam (see
        # ``tools/support/sqlite_conn.py``); data isolation is unchanged. The
        # shared harness (db_template.PathsTemplateMixin) builds one
        # pre-migrated board template per class; ``configure_paths()``
        # runs ``paths.configure()`` as before and swaps in a store
        # opened over a copy of the template.
        self.configure_paths(paths, root=self.tmpdir,
                             data_dir=os.path.join(self.tmpdir, "data"))
        # Point the durable event log at this test's board db
        # so publishes write durable rows into the throwaway database
        # instead of the real data/board.db.
        events_log.set_default_log(events_log.EventLog(
            paths.BOARD_DB_FILE, journal_mode="OFF"))

    def tearDown(self):
        events_log.set_default_log(None)
        if paths.scheduler is not None:
            paths.scheduler.stop()
        for name, value in self._orig.items():
            setattr(paths, name, value)
        if paths.chat_store is not None:
            paths.chat_store.close()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    # -- helpers -----------------------------------------------------------

    def _create_feature(self, title="Feature", description="", status=None):
        body = {"title": title, "description": description}
        if status is not None:
            body["status"] = status
        status_code, result = _request(self.base + "/api/board/features",
                                       "POST", body)
        self.assertEqual(status_code, 201, result)
        return result

    def _create_card(self, title="Card", feature_id=None):
        body = {"title": title}
        if feature_id is not None:
            body["feature_id"] = feature_id
        status, result = _request(self.base + "/api/board/cards", "POST",
                                  body)
        self.assertEqual(status, 201, result)
        return result

    def _move_feature(self, feature_id, status=None, position=None):
        body = {}
        if status is not None:
            body["status"] = status
        if position is not None:
            body["position"] = position
        return _request(self.base + "/api/board/features/%s/move" % feature_id,
                        "POST", body)

    def _start_fake_scheduler(self, result_status="stopped"):
        """Start a scheduler with a fake runner; wait until it runs a loop."""
        started = threading.Event()

        def fake_runner(card_arg, cancel_event, force_progress_event=None):
            started.set()
            cancel_event.wait(timeout=5)
            return _FakeResult(result_status)

        paths.scheduler = scheduler_module.Scheduler(
            paths.get_board_store(), fake_runner, poll_interval=0.05)
        paths.scheduler.start()
        self.assertTrue(started.wait(timeout=10),
                        "fake scheduler never started the loop")
