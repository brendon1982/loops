#!/usr/bin/env python3
"""Unit tests for the board + scheduler API endpoints in ralphman/server.py.

The HTTP handler is exercised through a real ThreadingHTTPServer bound to
an ephemeral port. ``server.configure()`` points every runtime file at a
temp dir, so the real ``data/`` folder is never touched.

Run with:  python -m unittest ralphman.tests.test_board_api -v
"""

import json
import os
import shutil
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

sys_path_hack = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
import sys
sys.path.insert(0, sys_path_hack)
sys.path.insert(0, os.path.join(sys_path_hack, "migrations"))

import paths  # noqa: E402
import server  # noqa: E402
import board as board_module  # noqa: E402
import events_log  # noqa: E402
import scheduler as scheduler_module  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from db_template import PathsTemplateMixin  # noqa: E402

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", ".."))
from tools.test_db import inspect_connect  # noqa: E402

_PATH_ATTRS = ("ROOT_DIR", "GOALS_DIR", "RUNS_DIR", "FEEDER_SCRIPT",
               "FEEDER_LOG", "FEEDER_PID_FILE", "LOOP_PID_FILE",
               "INSTANCE",
               "DATA_DIR", "CHAT_DB_FILE", "chat_store",
               "settings_store", "BOARD_DB_FILE", "board_store",
               "scheduler")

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


class BoardApiTest(PathsTemplateMixin, unittest.TestCase):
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
        # ``tools/sqlite_conn.py``): throwaway databases skip the WAL
        # close-time checkpoint. Data isolation is unchanged - every
        # test still gets its own temp dir and store. The shared
        # harness (db_template.PathsTemplateMixin) builds one
        # pre-migrated board template per class; ``configure_paths()``
        # runs ``paths.configure()`` as before and swaps in a store
        # opened over a copy of the template.
        self.configure_paths(paths, root=self.tmpdir,
                             data_dir=os.path.join(self.tmpdir, "data"))
        # Point the durable event log (goal 27) at this test's board db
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

    def _create_card(self, title="Card", description="", goal=""):
        status, body = _request(self.base + "/api/board/cards", "POST",
                                {"title": title, "description": description,
                                 "goal": goal})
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

    def _write_goal_events(self, card, rows):
        """Insert event rows directly into the card's goal DB.

        ``rows`` is a list of (iteration, kind, step, payload_dict).
        """
        conn = inspect_connect(card["goal_db"])
        try:
            for iteration, kind, step, payload in rows:
                conn.execute(
                    "INSERT INTO events (iteration, kind, step, payload, "
                    "created) VALUES (?, ?, ?, ?, ?)",
                    (iteration, kind, step, json.dumps(payload), time.time()))
            conn.commit()
        finally:
            conn.close()

    # -- GET /api/board ----------------------------------------------------

    def test_board_snapshot_empty(self):
        status, body = _request(self.base + "/api/board")
        self.assertEqual(status, 200)
        self.assertEqual(set(body["columns"]),
                         {"backlog", "todo", "wip", "done", "failed"})
        for cards in body["columns"].values():
            self.assertEqual(cards, [])

    def test_board_snapshot_groups_and_orders_by_position(self):
        a = self._create_card("A")
        b = self._create_card("B")
        self._move(a["id"], column="todo")
        self._move(b["id"], column="todo", position=0.1)
        status, body = _request(self.base + "/api/board")
        self.assertEqual(status, 200)
        todo = body["columns"]["todo"]
        self.assertEqual([c["id"] for c in todo], [b["id"], a["id"]])
        self.assertEqual([c["id"] for c in body["columns"]["backlog"]], [])

    # -- POST /api/board/cards ---------------------------------------------

    def test_create_card_happy_path(self):
        card = self._create_card("Fix the bug", "details here",
                                 "Goal title line\nGoal body line")
        self.assertEqual(card["title"], "Fix the bug")
        self.assertEqual(card["description"], "details here")
        self.assertEqual(card["column"], "backlog")
        self.assertTrue(os.path.isfile(card["goal_db"]))
        # A create history row exists.
        status, body = _request(
            self.base + "/api/board/cards/%s/history" % card["id"])
        self.assertEqual(status, 200)
        self.assertEqual(len(body["history"]), 1)
        self.assertEqual(body["history"][0]["reason"], "create")
        self.assertIsNone(body["history"][0]["from_column"])
        self.assertEqual(body["history"][0]["to_column"], "backlog")

    def test_create_card_empty_title_is_400(self):
        status, body = _request(self.base + "/api/board/cards", "POST",
                                {"title": "   "})
        self.assertEqual(status, 400)
        self.assertIn("title", body["error"].lower())

    def test_create_card_non_string_fields_are_400(self):
        for field in ("title", "description", "goal"):
            status, _ = _request(self.base + "/api/board/cards", "POST",
                                 {field: 42})
            self.assertEqual(status, 400, field)

    # -- GET /api/board/cards/<id> -----------------------------------------

    def test_get_card_returns_metadata_and_goal_text(self):
        card = self._create_card("T", "D", "First line\nSecond line")
        status, body = _request(self.base + "/api/board/cards/%s" % card["id"])
        self.assertEqual(status, 200)
        self.assertEqual(body["id"], card["id"])
        self.assertEqual(body["title"], "T")
        self.assertEqual(body["description"], "D")
        # The goal row's title follows the card title; the goal text's
        # first line becomes the body, the rest is kept verbatim.
        self.assertEqual(body["goal"]["title"], "T")
        self.assertEqual(body["goal"]["body"], "Second line")

    def test_get_card_unknown_id_is_404(self):
        status, _ = _request(self.base + "/api/board/cards/%s" % UNKNOWN_ID)
        self.assertEqual(status, 404)

    def test_get_card_malformed_id_is_404(self):
        status, _ = _request(self.base + "/api/board/cards/not-an-id")
        self.assertEqual(status, 404)

    def test_get_card_unknown_subpath_is_404(self):
        card = self._create_card()
        status, _ = _request(
            self.base + "/api/board/cards/%s/bogus" % card["id"])
        self.assertEqual(status, 404)

    # -- PUT /api/board/cards/<id> -----------------------------------------

    def test_update_card_backlog_only(self):
        card = self._create_card("Old", "old desc", "old goal")
        status, body = _request(
            self.base + "/api/board/cards/%s" % card["id"], "PUT",
            {"title": "New", "description": "new desc",
             "goal": "New goal title\nNew goal body"})
        self.assertEqual(status, 200)
        self.assertEqual(body["title"], "New")
        self.assertEqual(body["description"], "new desc")
        self.assertEqual(body["goal"]["title"], "New")
        self.assertEqual(body["goal"]["body"], "New goal body")

    def test_update_non_backlog_card_is_409(self):
        card = self._create_card()
        self._move(card["id"], column="todo")
        status, body = _request(
            self.base + "/api/board/cards/%s" % card["id"], "PUT",
            {"title": "Nope"})
        self.assertEqual(status, 409)
        self.assertIn("backlog", body["error"])

    def test_update_unknown_card_is_404(self):
        status, _ = _request(self.base + "/api/board/cards/%s" % UNKNOWN_ID,
                             "PUT", {"title": "Nope"})
        self.assertEqual(status, 404)

    def test_update_non_string_field_is_400(self):
        card = self._create_card()
        status, _ = _request(self.base + "/api/board/cards/%s" % card["id"],
                             "PUT", {"title": 42})
        self.assertEqual(status, 400)

    # -- DELETE /api/board/cards/<id> --------------------------------------

    def test_delete_card_removes_card_and_goal_db(self):
        card = self._create_card()
        goal_db = card["goal_db"]
        status, body = _request(
            self.base + "/api/board/cards/%s" % card["id"], "DELETE")
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertFalse(os.path.isfile(goal_db))
        status, _ = _request(self.base + "/api/board/cards/%s" % card["id"])
        self.assertEqual(status, 404)

    def test_delete_wip_card_is_409(self):
        card = self._create_card()
        self._move(card["id"], column="wip")
        status, body = _request(
            self.base + "/api/board/cards/%s" % card["id"], "DELETE")
        self.assertEqual(status, 409)
        self.assertIn("wip", body["error"])

    def test_delete_unknown_card_is_404(self):
        status, _ = _request(self.base + "/api/board/cards/%s" % UNKNOWN_ID,
                             "DELETE")
        self.assertEqual(status, 404)

    # -- POST /api/board/cards/<id>/move -----------------------------------

    def test_move_card_cross_column_writes_history(self):
        card = self._create_card()
        status, body = self._move(card["id"], column="todo")
        self.assertEqual(status, 200)
        self.assertEqual(body["column"], "todo")
        status, body = _request(
            self.base + "/api/board/cards/%s/history" % card["id"])
        self.assertEqual(status, 200)
        moves = [h for h in body["history"] if h["reason"] == "user"]
        self.assertEqual(len(moves), 1)
        self.assertEqual(moves[0]["from_column"], "backlog")
        self.assertEqual(moves[0]["to_column"], "todo")

    def test_move_card_same_column_position_reorders_without_history(self):
        a = self._create_card("A")
        b = self._create_card("B")
        before = _request(self.base + "/api/board/cards/%s/history" % a["id"])
        self.assertEqual(before[0], 200)
        status, body = self._move(a["id"], position=100.0)
        self.assertEqual(status, 200)
        self.assertEqual(body["column"], "backlog")
        self.assertGreater(body["position"], b["position"])
        after = _request(self.base + "/api/board/cards/%s/history" % a["id"])
        self.assertEqual(after[1], before[1])  # no new history row

    def test_move_wip_card_is_409(self):
        card = self._create_card()
        self._move(card["id"], column="wip")
        status, body = self._move(card["id"], column="done")
        self.assertEqual(status, 409)
        self.assertIn("wip", body["error"])

    def test_move_invalid_column_is_400(self):
        card = self._create_card()
        status, _ = self._move(card["id"], column="nowhere")
        self.assertEqual(status, 400)

    def test_move_unknown_card_is_404(self):
        status, _ = self._move(UNKNOWN_ID, column="todo")
        self.assertEqual(status, 404)

    def test_move_non_string_column_is_400(self):
        card = self._create_card()
        status, _ = _request(
            self.base + "/api/board/cards/%s/move" % card["id"], "POST",
            {"column": 42})
        self.assertEqual(status, 400)

    # -- POST /api/board/cards/<id>/stop -----------------------------------

    def test_stop_non_wip_card_is_409(self):
        card = self._create_card()
        status, body = _request(
            self.base + "/api/board/cards/%s/stop" % card["id"], "POST")
        self.assertEqual(status, 409)
        self.assertFalse(body["ok"])

    def test_stop_without_scheduler_is_409(self):
        card = self._create_card()
        self._move(card["id"], column="wip")
        status, body = _request(
            self.base + "/api/board/cards/%s/stop" % card["id"], "POST")
        self.assertEqual(status, 409)
        self.assertFalse(body["ok"])

    def _start_fake_scheduler(self, result_status="stopped"):
        """Start a scheduler with a fake runner; wait until it runs a loop.

        The card must already be in ``todo``. Returns the started event
        that fires when the fake runner is invoked.
        """
        started = threading.Event()

        def fake_runner(card_arg, cancel_event):
            started.set()
            cancel_event.wait(timeout=5)
            return _FakeResult(result_status)

        paths.scheduler = scheduler_module.Scheduler(
            paths.get_board_store(), fake_runner, poll_interval=0.05)
        paths.scheduler.start()
        self.assertTrue(started.wait(timeout=10),
                        "fake scheduler never started the loop")

    def test_stop_running_loop_is_200(self):
        card = self._create_card()
        self._move(card["id"], column="todo")
        try:
            self._start_fake_scheduler()
            status, body = _request(
                self.base + "/api/board/cards/%s/stop" % card["id"], "POST")
            self.assertEqual(status, 200)
            self.assertTrue(body["ok"])
        finally:
            paths.scheduler.stop()
            paths.scheduler = None

    def test_stop_wrong_card_is_409(self):
        card = self._create_card()
        other = self._create_card()
        self._move(card["id"], column="todo")
        try:
            self._start_fake_scheduler()
            status, body = _request(
                self.base + "/api/board/cards/%s/stop" % other["id"], "POST")
            self.assertEqual(status, 409)
            self.assertFalse(body["ok"])
        finally:
            paths.scheduler.stop()
            paths.scheduler = None

    def test_stop_unknown_card_is_404(self):
        status, _ = _request(
            self.base + "/api/board/cards/%s/stop" % UNKNOWN_ID, "POST")
        self.assertEqual(status, 404)

    # -- GET /api/board/cards/<id>/events ----------------------------------

    def test_card_events_paging(self):
        card = self._create_card()
        self._write_goal_events(card, [
            (1, "iteration", 0, {"a": 1}),
            (1, "step", 1, {"b": 2}),
            (2, "step", 2, {"c": 3}),
        ])
        status, body = _request(
            self.base + "/api/board/cards/%s/events?limit=2" % card["id"])
        self.assertEqual(status, 200)
        self.assertEqual(body["cardId"], card["id"])
        self.assertEqual(body["afterSeq"], 0)
        self.assertEqual(len(body["events"]), 2)
        self.assertEqual([e["seq"] for e in body["events"]], [1, 2])
        self.assertEqual(body["events"][0]["payload"], {"a": 1})
        last_seq = body["lastSeq"]
        status, body = _request(
            self.base + "/api/board/cards/%s/events?after_seq=%d"
            % (card["id"], last_seq))
        self.assertEqual(status, 200)
        self.assertEqual(len(body["events"]), 1)
        self.assertEqual(body["events"][0]["seq"], last_seq + 1)

    def test_card_events_unknown_card_is_404(self):
        status, _ = _request(
            self.base + "/api/board/cards/%s/events" % UNKNOWN_ID)
        self.assertEqual(status, 404)

    def test_card_events_negative_params_are_400(self):
        card = self._create_card()
        status, _ = _request(
            self.base + "/api/board/cards/%s/events?after_seq=-1" % card["id"])
        self.assertEqual(status, 400)

    # -- goal-detail read endpoints (goal 40) -------------------------------

    def _write_iterations(self, card, rows):
        """Insert iteration rows directly into the card's goal DB.

        ``rows`` is a list of (number, status, started, finished, steps,
        tokens) tuples.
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

    def test_card_iterations_happy_path(self):
        card = self._create_card()
        self._write_iterations(card, [
            (1, "complete", 100.0, 101.0, 3, None),
            (2, "running", 102.0, None, None, None),
        ])
        status, body = _request(
            self.base + "/api/board/cards/%s/iterations" % card["id"])
        self.assertEqual(status, 200)
        iterations = body["iterations"]
        self.assertEqual([i["number"] for i in iterations], [1, 2])
        self.assertEqual(iterations[0]["status"], "complete")
        self.assertEqual(iterations[0]["started"], 100.0)
        self.assertEqual(iterations[0]["finished"], 101.0)
        self.assertEqual(iterations[0]["steps"], 3)
        # tokens is currently always NULL (the engine never passes it).
        self.assertIsNone(iterations[0]["tokens"])
        self.assertIsNone(iterations[1]["finished"])

    def test_card_iterations_empty(self):
        card = self._create_card()
        status, body = _request(
            self.base + "/api/board/cards/%s/iterations" % card["id"])
        self.assertEqual(status, 200)
        self.assertEqual(body["iterations"], [])

    def test_card_iterations_unknown_card_is_404(self):
        status, _ = _request(
            self.base + "/api/board/cards/%s/iterations" % UNKNOWN_ID)
        self.assertEqual(status, 404)

    def test_get_card_includes_progress(self):
        card = self._create_card("T", "D", "First line\nSecond line")
        # No progress record yet: empty text, no timestamp.
        status, body = _request(
            self.base + "/api/board/cards/%s" % card["id"])
        self.assertEqual(status, 200)
        self.assertEqual(body["progress"], {"text": "", "updated": None})
        self._write_progress(card, "## Iteration 1\nDid some work.", 123.5)
        status, body = _request(
            self.base + "/api/board/cards/%s" % card["id"])
        self.assertEqual(status, 200)
        self.assertEqual(body["progress"]["text"],
                         "## Iteration 1\nDid some work.")
        self.assertEqual(body["progress"]["updated"], 123.5)
        # The goal payload is unchanged alongside the new field.
        self.assertEqual(body["goal"]["title"], "T")

    def test_card_tags_happy_path(self):
        card = self._create_card()
        store = paths.get_board_store()
        store.add_tags(card["id"], ["bug", "alpha"])
        status, body = _request(
            self.base + "/api/board/cards/%s/tags" % card["id"])
        self.assertEqual(status, 200)
        self.assertEqual(body["tags"], ["alpha", "bug"])

    def test_card_tags_empty(self):
        card = self._create_card()
        status, body = _request(
            self.base + "/api/board/cards/%s/tags" % card["id"])
        self.assertEqual(status, 200)
        self.assertEqual(body["tags"], [])

    def test_card_tags_unknown_card_is_404(self):
        status, _ = _request(
            self.base + "/api/board/cards/%s/tags" % UNKNOWN_ID)
        self.assertEqual(status, 404)

    def test_card_links_happy_path(self):
        card = self._create_card("Main")
        other = self._create_card("Other")
        store = paths.get_board_store()
        store.add_link(card["id"], other["id"], "depends_on")
        self._move(other["id"], column="todo")
        status, body = _request(
            self.base + "/api/board/cards/%s/links" % card["id"])
        self.assertEqual(status, 200)
        links = body["links"]
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0]["kind"], "depends_on")
        self.assertEqual(links[0]["direction"], "out")
        # The linked card resolves to {id, title, column}.
        self.assertEqual(links[0]["card"],
                         {"id": other["id"], "title": "Other",
                          "column": "todo"})

    def test_card_links_degrades_to_bare_id_when_target_deleted(self):
        card = self._create_card("Main")
        other = self._create_card("Other")
        store = paths.get_board_store()
        store.add_link(card["id"], other["id"], "related_to")
        # Simulate a deleted target: ``delete_card`` cascades link rows
        # away, but ``links_for_card`` documents that link rows may
        # outlive cards, so the endpoint must degrade gracefully.
        with store._board() as conn:
            conn.execute("DELETE FROM cards WHERE id = ?", (other["id"],))
            conn.commit()
        status, body = _request(
            self.base + "/api/board/cards/%s/links" % card["id"])
        self.assertEqual(status, 200)
        links = body["links"]
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0]["card"], other["id"])

    def test_card_links_unknown_card_is_404(self):
        status, _ = _request(
            self.base + "/api/board/cards/%s/links" % UNKNOWN_ID)
        self.assertEqual(status, 404)

    def test_card_comments_happy_path(self):
        card = self._create_card()
        store = paths.get_board_store()
        store.add_comment(card["id"], "user", "first")
        store.add_comment(card["id"], "assistant", "second")
        status, body = _request(
            self.base + "/api/board/cards/%s/comments" % card["id"])
        self.assertEqual(status, 200)
        comments = body["comments"]
        self.assertEqual([c["text"] for c in comments], ["first", "second"])
        self.assertEqual([c["author"] for c in comments],
                         ["user", "assistant"])
        self.assertEqual([c["card_id"] for c in comments],
                         [card["id"]] * 2)

    def test_card_comments_empty(self):
        card = self._create_card()
        status, body = _request(
            self.base + "/api/board/cards/%s/comments" % card["id"])
        self.assertEqual(status, 200)
        self.assertEqual(body["comments"], [])

    # -- POST /api/board/cards/<id>/tags (goal 41) ---------------------------

    def test_post_tags_add(self):
        card = self._create_card()
        status, body = _request(
            self.base + "/api/board/cards/%s/tags" % card["id"], "POST",
            {"add": ["bug", "alpha"]})
        self.assertEqual(status, 200)
        self.assertEqual(body["cardId"], card["id"])
        self.assertEqual(body["tags"], ["alpha", "bug"])
        # The GET endpoint reflects the same state.
        status, body = _request(
            self.base + "/api/board/cards/%s/tags" % card["id"])
        self.assertEqual(body["tags"], ["alpha", "bug"])

    def test_post_tags_remove(self):
        card = self._create_card()
        store = paths.get_board_store()
        store.add_tags(card["id"], ["bug", "alpha"])
        status, body = _request(
            self.base + "/api/board/cards/%s/tags" % card["id"], "POST",
            {"remove": ["bug"]})
        self.assertEqual(status, 200)
        self.assertEqual(body["tags"], ["alpha"])

    def test_post_tags_add_and_remove_together(self):
        card = self._create_card()
        store = paths.get_board_store()
        store.add_tags(card["id"], ["bug"])
        status, body = _request(
            self.base + "/api/board/cards/%s/tags" % card["id"], "POST",
            {"add": ["urgent"], "remove": ["bug"]})
        self.assertEqual(status, 200)
        self.assertEqual(body["tags"], ["urgent"])

    def test_post_tags_normalises_names(self):
        card = self._create_card()
        status, body = _request(
            self.base + "/api/board/cards/%s/tags" % card["id"], "POST",
            {"add": ["  Bug  ", "URGENT"]})
        self.assertEqual(status, 200)
        self.assertEqual(body["tags"], ["bug", "urgent"])
        # Removal normalises the same way.
        status, body = _request(
            self.base + "/api/board/cards/%s/tags" % card["id"], "POST",
            {"remove": ["BUG"]})
        self.assertEqual(status, 200)
        self.assertEqual(body["tags"], ["urgent"])

    def test_post_tags_requires_add_or_remove(self):
        card = self._create_card()
        status, body = _request(
            self.base + "/api/board/cards/%s/tags" % card["id"], "POST", {})
        self.assertEqual(status, 400)
        self.assertIn("add", body["error"])

    def test_post_tags_bad_payload_is_400(self):
        card = self._create_card()
        status, _ = _request(
            self.base + "/api/board/cards/%s/tags" % card["id"], "POST",
            {"add": "not-a-list"})
        self.assertEqual(status, 400)
        status, _ = _request(
            self.base + "/api/board/cards/%s/tags" % card["id"], "POST",
            {"add": [1, 2]})
        self.assertEqual(status, 400)

    def test_post_tags_unknown_card_is_404(self):
        status, _ = _request(
            self.base + "/api/board/cards/%s/tags" % UNKNOWN_ID, "POST",
            {"add": ["bug"]})
        self.assertEqual(status, 404)

    def test_post_tags_publishes_board_event(self):
        card = self._create_card()
        status, _ = _request(
            self.base + "/api/board/cards/%s/tags" % card["id"], "POST",
            {"add": ["bug"]})
        self.assertEqual(status, 200)
        rows = events_log.read_events("test", after_seq=0,
                                      channel="board")
        tag_events = [r for r in rows
                      if r["payload"].get("cardId") == card["id"]
                      and "tags" in r["payload"]]
        self.assertEqual(len(tag_events), 1)
        self.assertEqual(tag_events[0]["payload"]["cardId"], card["id"])
        self.assertEqual(tag_events[0]["payload"]["tags"], ["bug"])

    # -- POST /api/board/cards/<id>/comments (goal 41) -----------------------

    def test_post_comment_happy_path(self):
        card = self._create_card()
        status, body = _request(
            self.base + "/api/board/cards/%s/comments" % card["id"], "POST",
            {"text": "looks good", "author": "alice"})
        self.assertEqual(status, 201)
        self.assertEqual(body["card_id"], card["id"])
        self.assertEqual(body["text"], "looks good")
        self.assertEqual(body["author"], "alice")
        # The comment shows up in the Goal 40 comments endpoint.
        status, body = _request(
            self.base + "/api/board/cards/%s/comments" % card["id"])
        self.assertEqual(status, 200)
        self.assertEqual([c["text"] for c in body["comments"]],
                         ["looks good"])

    def test_post_comment_default_author(self):
        card = self._create_card()
        status, body = _request(
            self.base + "/api/board/cards/%s/comments" % card["id"], "POST",
            {"text": "hi"})
        self.assertEqual(status, 201)
        self.assertEqual(body["author"], "user")

    def test_post_comment_empty_text_is_400(self):
        card = self._create_card()
        status, body = _request(
            self.base + "/api/board/cards/%s/comments" % card["id"], "POST",
            {"text": "   "})
        self.assertEqual(status, 400)
        self.assertIn("empty", body["error"])
        status, _ = _request(
            self.base + "/api/board/cards/%s/comments" % card["id"], "POST",
            {})
        self.assertEqual(status, 400)

    def test_post_comment_unknown_card_is_404(self):
        status, _ = _request(
            self.base + "/api/board/cards/%s/comments" % UNKNOWN_ID, "POST",
            {"text": "hi"})
        self.assertEqual(status, 404)

    def test_post_comment_publishes_board_event(self):
        card = self._create_card()
        status, body = _request(
            self.base + "/api/board/cards/%s/comments" % card["id"], "POST",
            {"text": "note"})
        self.assertEqual(status, 201)
        rows = events_log.read_events("test", after_seq=0,
                                      channel="board")
        comment_events = [r for r in rows
                          if r["payload"].get("cardId") == card["id"]
                          and "comment" in r["payload"]]
        self.assertEqual(len(comment_events), 1)
        payload = comment_events[0]["payload"]
        self.assertEqual(payload["cardId"], card["id"])
        self.assertEqual(payload["comment"]["id"], body["id"])
        self.assertEqual(payload["comment"]["text"], "note")

    # -- history endpoints --------------------------------------------------

    def test_card_history_oldest_first(self):
        card = self._create_card()
        self._move(card["id"], column="todo")
        self._move(card["id"], column="done")
        status, body = _request(
            self.base + "/api/board/cards/%s/history" % card["id"])
        self.assertEqual(status, 200)
        history = body["history"]
        self.assertEqual(len(history), 3)
        self.assertEqual([h["to_column"] for h in history],
                         ["backlog", "todo", "done"])
        self.assertEqual([h["reason"] for h in history],
                         ["create", "user", "user"])
        ids = [h["id"] for h in history]
        self.assertEqual(ids, sorted(ids))  # oldest first

    def test_card_history_survives_deletion(self):
        card = self._create_card()
        self._move(card["id"], column="todo")
        status, _ = _request(self.base + "/api/board/cards/%s" % card["id"],
                             "DELETE")
        self.assertEqual(status, 200)
        status, body = _request(
            self.base + "/api/board/cards/%s/history" % card["id"])
        self.assertEqual(status, 200)
        self.assertEqual(len(body["history"]), 2)

    def test_board_history_newest_first_with_paging(self):
        a = self._create_card("A")
        b = self._create_card("B")
        self._move(a["id"], column="todo")
        self._move(b["id"], column="todo")
        self._move(a["id"], column="done")
        # Rows: a-create, b-create, a->todo, b->todo, a->done (5 total).
        status, body = _request(self.base + "/api/board/history")
        self.assertEqual(status, 200)
        history = body["history"]
        self.assertEqual(len(history), 5)
        ids = [h["id"] for h in history]
        self.assertEqual(ids, sorted(ids, reverse=True))  # newest first
        self.assertEqual(history[0]["to_column"], "done")
        # Paging: limit + offset.
        status, body = _request(self.base + "/api/board/history?limit=2&offset=1")
        self.assertEqual(status, 200)
        self.assertEqual(len(body["history"]), 2)
        self.assertEqual(body["history"][0]["id"], ids[1])
        self.assertEqual(body["history"][1]["id"], ids[2])

    def test_board_history_bad_params_are_400(self):
        status, _ = _request(self.base + "/api/board/history?limit=abc")
        self.assertEqual(status, 400)
        status, _ = _request(self.base + "/api/board/history?offset=x")
        self.assertEqual(status, 400)

    def test_history_rows_after_loop_outcomes(self):
        """Scheduler-driven moves record history with scheduler reasons."""
        card = self._create_card()
        self._move(card["id"], column="todo")

        def fake_runner(card_arg, cancel_event):
            return _FakeResult("complete")

        paths.scheduler = scheduler_module.Scheduler(
            paths.get_board_store(), fake_runner, poll_interval=0.05)
        paths.scheduler.start()
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            if paths.get_board_store().get_card(card["id"])["column"] == "done":
                break
            time.sleep(0.02)
        paths.scheduler.stop()
        paths.scheduler = None
        status, body = _request(
            self.base + "/api/board/cards/%s/history" % card["id"])
        self.assertEqual(status, 200)
        history = body["history"]
        self.assertEqual([h["to_column"] for h in history],
                         ["backlog", "todo", "wip", "done"])
        self.assertEqual([h["reason"] for h in history],
                         ["create", "user", "scheduler", "scheduler"])
        self.assertEqual(history[-1]["exit_status"], "complete")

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
        dep = store.create_card("Dependency", column="todo")
        dependent = store.create_card("Dependent", column="todo")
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


class _FakeResult:
    """Stand-in for ralphman.loop.engine.LoopResult in scheduler tests."""

    def __init__(self, status, error=""):
        self.status = status
        self.error = error
        self.iterations = 0
        self.final = ""


if __name__ == "__main__":
    unittest.main()
