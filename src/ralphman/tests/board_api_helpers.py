#!/usr/bin/env python3
"""Shared harness for the ``test_board_api_*`` route-group test modules.

Split out of the former ``test_board_api.py`` (goal: split by route
group, mirroring the ``ralphman/board_api/`` package layout).

The HTTP handler is exercised through a real ThreadingHTTPServer bound
to an ephemeral port. ``server.configure()`` points every runtime file
at a temp dir, so the real ``data/`` folder is never touched.

``BoardApiTestCase`` provides the shared server lifecycle, the
``paths`` snapshot/restore, and the small request helpers used by the
route-group modules.
"""

import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

sys_path_hack = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, sys_path_hack)
sys.path.insert(0, os.path.join(sys_path_hack, "migrations"))

import ralphman.paths  # noqa: E402
paths = ralphman.paths  # noqa: F811
import ralphman.server  # noqa: E402
server = ralphman.server  # noqa: F811
import ralphman.events_log  # noqa: E402
events_log = ralphman.events_log  # noqa: F811
import ralphman.scheduler as scheduler_module  # noqa: E402
scheduler = ralphman.scheduler  # noqa: F811

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from db_template import PathsTemplateMixin  # noqa: E402

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", ".."))
from tools.support.test_db import inspect_connect  # noqa: E402

# Canonical snapshot list: every mutable ``paths`` attribute (see
# ``paths_snapshot.py``).
from paths_snapshot import PATH_ATTRS as _PATH_ATTRS  # noqa: E402
#: A syntactically valid but nonexistent card id (32 hex chars).
UNKNOWN_ID = "0123456789abcdef0123456789abcdef"

#: ``serve_forever`` poll interval for the test HTTP servers. Kept small so
#: ``shutdown()`` returns promptly; see the ``setUp`` comment.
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


class BoardApiTestCase(PathsTemplateMixin, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # One HTTP server for the whole class: the handler resolves the
        # board store through ``paths`` at request time, so each test's
        # ``paths.configure()`` (fresh temp dir, fresh store) is honoured
        # by the shared server. Per-test servers cost a socket bind,
        # listen, serve_forever thread and blocking shutdown per test.
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0),
                                         server.RalphManHandler)
        cls.base = "http://127.0.0.1:%d" % cls.server.server_address[1]
        # ``serve_forever`` polls for the shutdown flag every
        # ``poll_interval`` seconds, and ``shutdown()`` blocks until the
        # loop observes it. The 0.5s default therefore charges the class
        # a flat half-second on teardown; 0.01s keeps shutdown responsive
        # without meaningfully loading the CPU.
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
        # ``tools/support/sqlite_conn.py``): throwaway databases skip the WAL
        # close-time checkpoint. Data isolation is unchanged - every
        # test still gets its own temp dir and store. The shared
        # harness (db_template.PathsTemplateMixin) builds one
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

    def _create_feature(self, title="Feature"):
        """Create a feature via the API; returns its body."""
        status, body = _request(self.base + "/api/board/features", "POST",
                                {"title": title})
        self.assertEqual(status, 201, body)
        return body

    def _create_card(self, title="Card", description="", goal="",
                     feature_id=None):
        # Cards must be scoped to a feature; create a fresh one each
        # time so the card is always eligible for the board APIs, unless
        # the caller supplies an explicit feature_id.
        if feature_id is None:
            feature_id = self._create_feature("Feature %s" % title)["id"]
        status, body = _request(self.base + "/api/board/cards", "POST",
                                {"title": title, "description": description,
                                 "goal": goal, "feature_id": feature_id})
        self.assertEqual(status, 201, body)
        return body

    def _move(self, card_id, column=None, position=None):
        body = {}
        if column is not None:
            body["column"] = column
        if position is not None:
            body["position"] = position
        return _request(self.base + "/api/board/cards/%s/move" % card_id,
                        "POST", body)

    def _write_goal_events(self, card, rows, run_id=None):
        """Insert event rows directly into the card's goal DB.

        ``rows`` is a list of (iteration, kind, step, payload_dict).
        Every row carries ``run_id`` (NULL by default, matching
        pre-identity legacy history; pass a run id to stamp all rows
        with it).
        """
        conn = inspect_connect(card["goal_db"])
        try:
            for iteration, kind, step, payload in rows:
                conn.execute(
                    "INSERT INTO events (run_id, iteration, kind, step, "
                    "payload, created) VALUES (?, ?, ?, ?, ?, ?)",
                    (run_id, iteration, kind, step, json.dumps(payload),
                     time.time()))
            conn.commit()
        finally:
            conn.close()

    def _write_iterations(self, card, rows):
        """Insert iteration rows directly into the card's goal DB.

        ``rows`` is a list of (number, status, started, finished, steps,
        tokens) tuples. Rows carry a NULL ``run_id`` (legacy shape).
        """
        conn = inspect_connect(card["goal_db"])
        try:
            for row in rows:
                conn.execute(
                    "INSERT OR REPLACE INTO iterations "
                    "(number, status, started, finished, steps, tokens) "
                    "VALUES (?, ?, ?, ?, ?, ?)", row)
            conn.commit()
        finally:
            conn.close()

    def _write_run_iterations(self, card, run_id, rows):
        """Insert iteration rows stamped with a run id.

        ``rows`` is a list of (number, status, started, finished, steps,
        tokens) tuples, same shape as :meth:`_write_iterations`.
        """
        conn = inspect_connect(card["goal_db"])
        try:
            for row in rows:
                conn.execute(
                    "INSERT OR REPLACE INTO iterations "
                    "(run_id, number, status, started, finished, steps, "
                    "tokens) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (run_id,) + tuple(row))
            conn.commit()
        finally:
            conn.close()

    def _write_progress(self, card, text, updated):
        """Write the goal DB's single-row progress record."""
        conn = inspect_connect(card["goal_db"])
        try:
            conn.execute(
                "INSERT OR REPLACE INTO progress (id, text, updated) "
                "VALUES (1, ?, ?)", (text, updated))
            conn.commit()
        finally:
            conn.close()

    def _start_fake_scheduler(self, result_status="stopped",
                              observe_force=False):
        """Start a scheduler with a fake runner; wait until it runs a loop.

        The card must already be in ``todo``. Returns the started event
        that fires when the fake runner is invoked.

        With ``observe_force`` the runner captures the ``cancel_event``
        and ``force_progress_event`` it was handed into the returned
        dict, so a test can drive the scheduler's
        ``force_progress_current()`` and assert on the exact per-run
        signals that loop received.
        """
        started = threading.Event()
        signals = {}

        def fake_runner(card_arg, cancel_event, force_progress_event=None):
            started.set()
            signals["cancel"] = cancel_event
            signals["force_progress"] = force_progress_event
            cancel_event.wait(timeout=5)
            return _FakeResult(result_status)

        paths.scheduler = scheduler_module.Scheduler(
            paths.get_board_store(), fake_runner, poll_interval=0.05)
        paths.scheduler.start()
        self.assertTrue(started.wait(timeout=10),
                        "fake scheduler never started the loop")
        return signals

    def _board_rows(self, event_type=None):
        """Durable board-channel rows from this test's event log.

        ``event_type`` filters on the row's durable ``type`` column.
        """
        import ralphman.events_log  # noqa: F401  (re-exported by this module)
        rows = events_log.read_events("force-progress-test",
                                      channel=events_log.BOARD_CHANNEL)
        if event_type is not None:
            rows = [row for row in rows if row["type"] == event_type]
        return rows
