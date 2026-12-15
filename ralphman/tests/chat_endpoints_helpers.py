#!/usr/bin/env python3
"""Shared helpers for the /api/chats endpoint test modules.

Split out of the former ``test_chat_endpoints.py`` (goal: split by area,
mirroring the endpoint groups: catalogue, messages/turns, reordering).
The modules import the re-exported names below so each test file stays
self-contained.

The HTTP handler is exercised through a real ThreadingHTTPServer bound to
an ephemeral port; the chat turn is faked by replacing
``chat_api.chat_engine.run_chat_turn``.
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

import chat_api  # noqa: E402,F401
import events_log  # noqa: E402,F401
import paths  # noqa: E402,F401
import server  # noqa: E402,F401
import chat_engine  # noqa: E402,F401
from chats import ChatStore  # noqa: E402,F401

#: ``serve_forever`` poll interval for the test HTTP servers. Kept small so
#: ``shutdown()`` returns promptly; see ``test_board_api.py`` for details.
TEST_POLL_INTERVAL = 0.01

# Canonical snapshot list: every mutable ``paths`` attribute (see
# ``paths_snapshot.py``).
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from paths_snapshot import PATH_ATTRS as _PATH_ATTRS  # noqa: E402
from db_template import PathsTemplateMixin  # noqa: E402

# ``chat_classifier.maybe_classify_chat`` (reached on turn completion)
# publishes on the default log via the dual-import pattern: prefer the
# package-qualified ``ralphman.events_log`` module, fall back to the
# top-level ``events_log``. The two module objects have separate
# ``_default_log`` globals, so the test base must set the default on
# both (same pattern as ``coordinator_helpers.py``).
_pkg_events_log = sys.modules.get("ralphman.events_log")  # noqa: E402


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


class ChatEndpointsTest(PathsTemplateMixin, unittest.TestCase):
    """Base class: shared HTTP server plus per-test paths/store isolation.

    One HTTP server for the whole class: the handler resolves the
    chat store through ``paths`` at request time, so each test's
    ``paths.configure()`` (fresh temp dir, fresh store) is honoured
    by the shared server. Per-test servers cost a socket bind,
    listen, serve_forever thread and blocking shutdown per test.

    The board store is built from a class-level pre-migrated template
    (``db_template.PathsTemplateMixin``); each test still gets its own
    temp dir and store copy.
    """

    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0),
                                         server.RalphManHandler)
        cls.base = "http://127.0.0.1:%d" % cls.server.server_address[1]
        # A small ``poll_interval`` keeps ``shutdown()`` responsive; the
        # 0.5s default would charge the class a flat half-second on
        # teardown. See ``test_board_api.py`` for the full rationale.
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
        # Class-level template directory + per-test template copy
        # (PathsTemplateMixin).
        super().setUp()
        self.tmpdir = tempfile.mkdtemp()
        self._orig = {name: getattr(paths, name) for name in _PATH_ATTRS}
        self._orig_turn = chat_api.chat_engine.run_chat_turn
        # Keep every runtime file (catalogue, settings, pid/log) inside
        # the temp dir so the real data directory is never touched.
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
        # Reset the module-global turn manager's stop-flag seam
        # so the lazy default resolves THIS test's freshly configured
        # chat store (a previous test's tearDown may have left the seam
        # pointing at a store that has since been closed).
        chat_api.turn_manager_module.manager._stop_store = None
        # Point the durable event log at this test's board db so a turn
        # completion's classifier publish writes durable rows into the
        # throwaway database instead of the real data/board.db.
        self.log = events_log.EventLog(paths.BOARD_DB_FILE)
        events_log.set_default_log(self.log)
        if _pkg_events_log is not None:
            _pkg_events_log.set_default_log(self.log)

    def tearDown(self):
        events_log.set_default_log(None)
        if _pkg_events_log is not None:
            _pkg_events_log.set_default_log(None)
        chat_api.chat_engine.run_chat_turn = self._orig_turn
        # The turn manager is module-global; clear its turn records so
        # each test starts with no turns (per-test isolation, matching
        # the pre-shared-server behaviour where the manager was fresh).
        chat_api.turn_manager_module.manager._turns.clear()
        for name, value in self._orig.items():
            setattr(server, name, value)
        if paths.chat_store is not None:
            paths.chat_store.close()
        # Clear the module-global turn manager's stop-flag seam
        # BEFORE the store above is closed - leaving it pointed at a
        # closed store would break the next test (which resets the seam
        # to None in setUp, letting the lazy default resolve its own
        # store). No stop flag leaks across tests either way.
        chat_api.turn_manager_module.manager._stop_store = None
        shutil.rmtree(self.tmpdir, ignore_errors=True)
        # Per-test template-copy cleanup (PathsTemplateMixin).
        super().tearDown()

    def _fake_turn(self, reply="fake reply"):
        """Replace run_chat_turn with a fake that stores a canned reply."""
        def fake_turn(*, store, chat_id, user_text, **kwargs):
            store.add_message(chat_id, "user", user_text)
            store.add_message(chat_id, "assistant", reply)
            return {"reply": reply}
        chat_api.chat_engine.run_chat_turn = fake_turn

    def _wait_turn(self, chat_id, timeout=5.0):
        """Wait until no turn is running for ``chat_id``. True if it ended."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            if not chat_api.turn_manager_module.manager.is_running(chat_id):
                return True
            time.sleep(0.02)
        return False