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
import logging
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

import ralphman.chat_api  # noqa: E402,F401
chat_api = ralphman.chat_api  # noqa: F811
import ralphman.chat_api.watch as watch_module  # noqa: E402
import ralphman.events_log  # noqa: E402,F401
events_log = ralphman.events_log  # noqa: F811
import ralphman.queue_dispatch  # noqa: E402,F401
queue_dispatch = ralphman.queue_dispatch  # noqa: F811
import ralphman.paths  # noqa: E402,F401
paths = ralphman.paths  # noqa: F811
import ralphman.server  # noqa: E402,F401
server = ralphman.server  # noqa: F811
import ralphman.chat_engine  # noqa: E402,F401
chat_engine = ralphman.chat_engine  # noqa: F811
from ralphman.chats import ChatNotFoundError, ChatStore  # noqa: E402,F401
#: ``serve_forever`` poll interval for the test HTTP servers. Kept small so
#: ``shutdown()`` returns promptly; see ``test_board_api.py`` for details.
TEST_POLL_INTERVAL = 0.01

# Client tripwire, installed by the importing test modules' own
# ``setUpModule`` (unittest runs the test module's hooks, never a
# helper's). Invariant: nothing in a service-layer test reaches a real
# model call — the turn is faked through ``run_chat_turn``, so a seam
# miss must fail loudly instead of issuing an HTTP call to a real
# inference engine.
from ralphman.shared import client_tripwire  # noqa: E402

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


def wait_chat_settled(chat_id, timeout=5.0):
    """Poll until the chat's turn activity is FULLY settled; True on settle.

    The settle condition (see ``ChatEndpointsTest._wait_turn`` for why
    every leg matters): no turn running for the chat, the chat's queue
    empty, and no queue-dispatcher thread in flight. Anchored to the
    first live turn observed so the wait never reports "settled" while
    a later turn (a queued dispatch, say) is genuinely in flight.
    """
    import ralphman.queue_dispatch
    manager = chat_api.turn_manager_module.manager
    store = paths.get_chat_store()
    deadline = time.time() + timeout
    settled = False
    while True:
        turn = manager.get_turn(chat_id)
        anchored_alive = (turn is not None
                          and turn.thread is not None
                          and turn.thread.is_alive())
        dispatchers_alive = any(
            t.name.startswith("ralphman-queue-dispatch-%s" % chat_id)
            and t.is_alive() for t in threading.enumerate())
        with queue_dispatch._dispatch_lock:
            try:
                queue_empty = not store.list_queued(chat_id)
            except ChatNotFoundError:
                # The chat was deleted mid-wait: no queue can exist,
                # nothing is pending. A deliberate semantic, not a
                # swallowed failure - but log it anyway so the
                # deletion-during-wait path stays diagnosable.
                logging.getLogger("ralphman.tests.chat-endpoints").debug(
                    "chat %s vanished while waiting for settle",
                    chat_id, exc_info=True)
                queue_empty = True
            # Re-check liveness inside the lock: a drain that began
            # before we took it may have spawned its turn by now.
            settled = (queue_empty and not dispatchers_alive
                       and not manager.is_running(chat_id)
                       and not anchored_alive)
        if settled:
            return True
        if time.time() >= deadline:
            return False
        time.sleep(0.02)


#: Thread-name prefixes for the per-chat runtime threads that must be
#: quiescent before the chat store can be closed safely (see
#: ``join_runtime_threads``).
_TURN_THREAD_PREFIXES = ("chat-turn-", "ralphman-queue-dispatch-")

#: Name of the daemon thread every ``ChatStore`` runs for its periodic
#: flush. Not per-test runtime state: it is closed when the store
#: closes, and the store guard checks it at module end - teardown must
#: never join on it (see ``join_runtime_threads``).
_FLUSH_THREAD_NAME = "chat-store-flush"


def join_runtime_threads(timeout=5.0, extra=()):
    """Block until every chat-turn worker / queue-dispatch thread exits.

    ``extra`` names additional threads (e.g. threads spawned during
    this test, such as the HTTP handler thread that runs a
    cancel-watch's settle-resume synchronously) to join alongside the
    prefix scan: a thread whose name does not match
    :data:`_TURN_THREAD_PREFIXES` still gets the join when listed here.
    A thread in ``extra`` is only ever waited on while it is alive —
    a finished thread is skipped, never re-joined. The caller must NOT
    list threads that outlive the test by design (e.g. the
    chat-store flush thread): ``join`` blocks until a thread exits, so
    one long-lived member makes every call burn the full timeout.

    Liveness-based: the convergence condition is "no thread with a
    :data:`_TURN_THREAD_PREFIXES` name is alive", re-checked every
    round, so a dispatch thread that exits just after a scan and
    spawns a final turn worker cannot slip past the check. The
    deadline only bounds a genuinely wedged worker; it is never the
    mechanism that makes teardown safe (the same principle as
    :func:`wait_chat_settled`).

    Why teardown needs this: a turn worker that outlives the test
    body observes the store close underneath it ("Chat store is
    closed" from a late write) or fires its completion hooks against
    a closed store / a later test's state. Waiting on thread
    liveness - not a sleep - makes that window impossible.
    """
    extra = list(extra)
    deadline = time.monotonic() + timeout
    while True:
        threads = [t for t in threading.enumerate()
                   if any(t.name.startswith(p)
                          for p in _TURN_THREAD_PREFIXES)]
        # Liveness check inside the loop: an ``extra`` thread that
        # exits mid-join must not keep the round spinning past the
        # deadline with nothing left to wait for.
        extra_alive = [t for t in extra if t.is_alive()]
        if extra_alive:
            threads.extend(extra_alive)
        if not threads:
            return True
        for t in threads:
            t.join(timeout=0.05)
        if time.monotonic() >= deadline:
            # Bounded: report survivors instead of hanging teardown.
            return not [t for t in threads if t.is_alive()]


def stop_and_settle(base, chat_id, timeout=5.0):
    """POST ``/stop`` repeatedly until the chat is FULLY settled.

    One stop is not enough once a busy send has armed the queue
    dispatcher: the dispatcher drains the queue after EVERY terminal
    state and ``clear_stop``s the chat's stop flag at dispatch time,
    so a message enqueued during the first turn turns into a second
    turn no stop has cancelled yet. And the second turn's cancel
    check only reads the turn's own cancel flag (not the durable
    stop flag), so the ONLY thing that can cancel it is a ``/stop``
    landing while it runs. This loop therefore interleaves short
    stops with short settle checks instead of one long wait:

    * a stop landing while a turn runs cancels it (repeat stops on a
      running turn are harmless no-ops);
    * a stop landing in the dispatch window (turn ended, dispatched
      turn not spawned yet) gets a 409 - ignored here: the next cycle
      catches the dispatched turn once it exists;
    * once the last turn is cancelled the dispatcher finds an empty
      queue, does not re-arm, and the chat settles.

    Every cycle is a single non-blocking settle check plus a short
    sleep, so the loop converges in a handful of cycles however the
    interleaving falls - and never burns the deadline waiting for a
    turn that only a future stop can cancel. Returns True when the
    chat ends settled, False when the deadline passes.
    """
    deadline = time.time() + timeout
    while True:
        _request(base + "/api/chats/%s/stop" % chat_id, "POST", {})
        # A zero-timeout settle check: True only when nothing runs,
        # the queue is empty, and no dispatcher is in flight - a
        # settle that survives the dispatched-turn window.
        if wait_chat_settled(chat_id, timeout=0):
            return True
        if time.time() >= deadline:
            # Deadline: one last check in case the final cancellation
            # landed between the sleep and now.
            return wait_chat_settled(chat_id, timeout=0)
        time.sleep(0.02)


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

    Per-test isolation of the module-global turn machinery: tearDown
    joins the per-chat turn/dispatch threads (liveness-based, see
    :func:`join_runtime_threads`) and clears the turn manager's
    turn/completion records plus the queue dispatcher's armed set
    before closing this test's store. A worker or armed hook that
    survived the test body would otherwise fire against the next
    test's freshly configured store - or, worst case, write through a
    connection racing this teardown's ``close()``.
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
        # Client tripwire: nothing in a service-layer test may reach a
        # real model call; a seam miss raises here instead of issuing an
        # HTTP request to an inference engine. Idempotent, so modules
        # that also install it in their own setUpModule are unaffected.
        client_tripwire.setUpModule()
        self.tmpdir = tempfile.mkdtemp()
        self._orig = {name: getattr(paths, name) for name in _PATH_ATTRS}
        self._orig_turn = chat_api.chat_engine.run_chat_turn
        # Threads alive at setUp: tearDown joins every thread CREATED
        # during the test (set difference), closing the window where a
        # worker spawned just before the tearDown scan would escape it.
        # The chat-store flush thread is excluded by name: it is a
        # long-lived daemon (one per ChatStore, closed at the module's
        # end), so joining on it would burn the full timeout on every
        # single tearDown.
        self._threads_before = {t for t in threading.enumerate()
                                if t.name != _FLUSH_THREAD_NAME}
        # Cancel-watch resume seam: the base default is a RECORDING
        # fake, never the real ``chat_api.resume_chat_turn`` — with the
        # seam unset the cancel-watch path lazily resolves the real
        # resume entry point, which would run a real engine turn from a
        # test. A test that asserts resume calls reads ``self.resumes``
        # instead of patching the seam locally.
        self._orig_resume_fn = getattr(watch_module, "_resume_fn", None)
        self.resumes = []
        watch_module._resume_fn = self._record_resume
        # Keep every runtime file (catalogue, settings, pid/log) inside
        # the temp dir so the real data directory is never touched.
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
        # Reset the module-global turn manager's stop-flag seam
        # so the lazy default resolves THIS test's freshly configured
        # chat store (a previous test's tearDown may have left the seam
        # pointing at a store that has since been closed).
        chat_api.turn_manager_module.manager._stop_store = None
        # Defensive reset of the queue dispatcher's per-test-global
        # state (tearDown already clears it, but a previous module's
        # crash must not leak an armed chat into this test).
        with queue_dispatch._armed_lock:
            queue_dispatch._armed.clear()
        with chat_api.turn_manager_module.manager._lock:
            chat_api.turn_manager_module.manager._completions.clear()
        # Point the durable event log at this test's board db so a turn
        # completion's classifier publish writes durable rows into the
        # throwaway database instead of the real data/board.db.
        self.log = events_log.EventLog(paths.BOARD_DB_FILE)
        events_log.set_default_log(self.log)
        if _pkg_events_log is not None:
            _pkg_events_log.set_default_log(self.log)

    def tearDown(self):
        client_tripwire.tearDownModule()
        events_log.set_default_log(None)
        if _pkg_events_log is not None:
            _pkg_events_log.set_default_log(None)
        # The turn manager is module-global; clear its turn records so
        # each test starts with no turns (per-test isolation, matching
        # the pre-shared-server behaviour where the manager was fresh).
        # The one-shot completion hooks (queue-dispatch registrations)
        # and the dispatcher's armed set are per-chat module-global
        # state too: a hook left registered fires at the NEXT test's
        # turn completion for the same chat id space, and an armed set
        # left populated suppresses the next test's arm registration
        # (its queued message would never dispatch). Clear all three.
        # Before clearing, join this test's per-chat worker/dispatch
        # threads plus every thread created during the test body (the
        # set difference vs. ``_threads_before``, so an unrelated
        # long-lived test thread is never joined): the cancel-watch
        # resume path runs a settle-resume turn SYNCHRONOUSLY in an
        # HTTP handler thread whose name matches neither prefix, and
        # a turn worker spawned just before the tearDown scan would
        # otherwise escape it. Liveness-based (see
        # ``join_runtime_threads``): a worker still running when the
        # store below is closed writes through a connection racing
        # close() - the shutdown-race fingerprint in the failure logs.
        handler_threads = [t for t in threading.enumerate()
                           if t not in self._threads_before
                           and t.name != _FLUSH_THREAD_NAME]
        if not join_runtime_threads(extra=handler_threads):
            logging.getLogger("ralphman.tests.chat-endpoints").warning(
                "chat turn/dispatch threads still alive at teardown; "
                "closing the store under them")
        chat_api.chat_engine.run_chat_turn = self._orig_turn
        # Restore the cancel-watch resume seam (including None: the
        # production lazy default re-resolves per process, so leaving
        # this test's recording fake behind would poison later tests).
        watch_module._resume_fn = self._orig_resume_fn
        manager = chat_api.turn_manager_module.manager
        manager._turns.clear()
        with manager._lock:
            manager._completions.clear()
        with queue_dispatch._armed_lock:
            queue_dispatch._armed.clear()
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

    def _record_resume(self, chat_id):
        """Default cancel-watch resume seam: record the chat id.

        Never runs the engine; ``self.resumes`` is the assertion
        surface for tests that care about resume calls (the production
        ``chat_api.resume_chat_turn`` must stay out of service-layer
        tests — see ``setUp``).
        """
        self.resumes.append(chat_id)

    def _fake_turn(self, reply="fake reply"):
        """Replace run_chat_turn with a fake that stores a canned reply."""
        def fake_turn(*, store, chat_id, user_text, **kwargs):
            store.add_message(chat_id, "user", user_text)
            store.add_message(chat_id, "assistant", reply)
            return {"reply": reply}
        chat_api.chat_engine.run_chat_turn = fake_turn

    def _wait_turn(self, chat_id, timeout=5.0):
        """Wait until the chat's turn activity is FULLY settled.

        Thin wrapper over :func:`wait_chat_settled`. True when no turn
        is running and nothing is pending: the chat's queue is empty
        and the queue-dispatcher thread that drains it after a turn
        ends (``queue_dispatch._wait_and_dispatch``) is gone. Anchored
        to the first live turn observed for the chat so the wait never
        reports "settled" while a later turn (a queued dispatch, say)
        is genuinely in flight — nor while the dispatcher could still
        drain the queue into one. A test that starts no turn at all
        keeps the original semantics (returns True when nothing runs
        and the queue is empty).

        Why the settle condition matters: returning True the moment
        ``is_running`` flips False races the queue dispatcher — a
        message enqueued during the turn drains into a NEW turn a few
        milliseconds after the old one's worker exits. A caller could
        observe True, proceed to teardown, and close the store under
        the dispatched turn ("Chat store is closed" on the worker), or
        the window could stretch past the deadline while a legitimate
        turn ran. See :func:`wait_chat_settled` for the full rationale.
        """
        return wait_chat_settled(chat_id, timeout=timeout)
