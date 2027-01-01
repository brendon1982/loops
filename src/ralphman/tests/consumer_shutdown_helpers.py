#!/usr/bin/env python3
"""Shared fixtures for the consumer shutdown test modules.

The durable-queue consumers (watch dispatcher, chat consumer) and
the coordinator's housekeeping loop must drain cleanly inside
``shutdown_all()``:

* every consumer's ``stop()`` is bounded — a consumer that ignores its
  stop event is abandoned (logged), never waited on forever;
* the drain happens BEFORE the stores close, so no consumer is
  mid-transaction on board.db or a chat db when the connections close;
* a subscription fired mid-shutdown stays in a recoverable state
  (``fired`` with the startup replay, or ``pending``);
* a classification job interrupted mid-flight stays retryable (the
  ``claim_classification`` guard prevents double-processing);
* ``shutdown_all()`` is idempotent: the signal path and the atexit
  backstop drain each consumer exactly once.

The resume and classification seams are injected as fakes, so no
network and no model are involved.

This module holds the shared test base class and the module aliases
the shutdown path's consumers actually use; the per-area tests live
in ``test_consumer_shutdown_dispatcher.py`` and
``test_consumer_shutdown_paths.py``.
"""

from __future__ import annotations

import os
import sys
import threading
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "migrations"))

try:
    from ralphman import migrations
except ImportError:  # running with ralphman/ itself on sys.path
    import migrations

from ralphman.migrations import board_migrations  # noqa: E402,F401  (registers the schemas)
from ralphman.migrations import chat_migrations  # noqa: E402,F401  (registers the schemas)
from ralphman.chat_support import chat_classifier  # noqa: E402,F401
from ralphman.consumers import chat as chat_consumer  # noqa: E402
import ralphman.chat_engine  # noqa: E402,F401
chat_engine = ralphman.chat_engine  # noqa: F811
import ralphman.coordinator as coordinator_module  # noqa: E402
coordinator = ralphman.coordinator  # noqa: F811
import ralphman.events_log  # noqa: E402
events_log = ralphman.events_log  # noqa: F811
import ralphman.paths  # noqa: E402,F401
paths = ralphman.paths  # noqa: F811
import ralphman.processes  # noqa: E402,F401
processes = ralphman.processes  # noqa: F811
from ralphman.chat_support import turns as turn_manager_module  # noqa: E402
import ralphman.watch_dispatcher as watch_dispatcher  # noqa: E402
from ralphman.chats import ChatStore  # noqa: E402
from ralphman.watch_dispatcher import WatchDispatcher  # noqa: E402
from tools.feature_board import watch_support  # noqa: E402

# ``coordinator`` imports the package-qualified ``ralphman.events_log``
# (its try-branch succeeds whenever the parent dir is importable), so
# the top-level ``events_log`` and the coordinator's module can be two
# distinct module objects with separate ``_default_log`` globals (the
# dual-import pattern ``test_coordinator.py`` documents). Alias the
# objects the shutdown path's consumers actually use.
coord_events_log = coordinator_module.events_log  # noqa: E402
dispatcher_events_log = watch_dispatcher.events_log  # noqa: E402
chat_consumer_classifier = chat_consumer.chat_classifier  # noqa: E402
chat_consumer_events_log = chat_consumer.events_log  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from db_template import BoardTemplateMixin  # noqa: E402
from waiting import wait_until  # noqa: E402
from ralphman.coordinator import Coordinator  # noqa: E402
# Canonical snapshot list: every mutable ``paths`` attribute (see
# ``paths_snapshot.py``).
from paths_snapshot import (  # noqa: E402
    PATH_ATTRS as _PATH_ATTRS,
    restore_paths,
    snapshot_paths,
)


from waiting import wait_until as _wait_until  # noqa: E402
from ralphman.shared import chat_store_guard  # noqa: E402


class ConsumerShutdownTestBase(BoardTemplateMixin, unittest.TestCase):
    # The consumers' threads and the turn workers touch the board
    # database concurrently: keep the production WAL default (the same
    # rule ``test_coordinator.py`` documents).
    template_journal_mode = None

    # Originals of the ``paths`` slots the straggler sandbox mutates
    # (captured once per class, restored in ``tearDownClass``).
    _straggler_sandboxed = False
    _saved_paths_slot = None
    _saved_chat_db_file = None

    #: ``paths`` slots the straggler sandbox owns for the rest of the
    #: process: the per-test ``paths`` restore must skip them once the
    #: sandbox is active.
    _PATHS_RESTORE_SKIP = ("chat_store", "CHAT_DB_FILE")

    def setUp(self):
        super().setUp()
        # Test methods may snapshot the mutable ``paths`` surface
        # themselves (shutdown wiring); keep a per-test copy around so
        # a method that mutates without restoring cannot leak into the
        # next test.
        self._paths_saved = snapshot_paths()
        # The durable event log points at this test's board
        # db, aliased into every module object the consumers use.
        self.log = events_log.EventLog(self.board_path)
        for module in (events_log, coord_events_log, dispatcher_events_log,
                       chat_consumer_events_log):
            module.set_default_log(self.log)
        # A real chat store in the test's temp dir.
        self.chat_store = ChatStore(
            os.path.join(self.tmpdir, "chats.db"), journal_mode=None)
        # The resume entry point is injected as a fake: every
        # call is recorded; no engine, no network.
        self.resume_calls = []
        self.classify_calls = []
        self.resume_lock = threading.Lock()

        def fake_resume(chat_id):
            with self.resume_lock:
                self.resume_calls.append(chat_id)

        # The module-global turn manager's stop-flag seam is
        # repointed at this test's chat store — the lazy default would
        # resolve ``paths.get_chat_store()`` (the production catalogue)
        # and leak stop flags across tests.
        self._orig_stop_store = turn_manager_module.manager._stop_store
        turn_manager_module.manager._stop_store = self.chat_store
        self.dispatcher = WatchDispatcher(
            self.store, self.chat_store, event_log=self.log,
            turn_manager=turn_manager_module.manager,
            resume_fn=fake_resume, poll_interval=0.02)
        self.coordinator = Coordinator(
            self.store, board_path=self.board_path, workspace=self.tmpdir,
            refresh_interval=0.02)
        # The classification seam is injected as a fake: a stray
        # ``chat.classify`` row must never reach the real HTTP client.
        # The default delegates to the classifier, which resolves its
        # own ``_test_chat_fn`` seam — tests that need to observe or
        # block the model call replace ``self.classify_fn`` (the
        # consumer resolves it per attempt, like the classifier does).
        self.classify_fn = self._default_classify_fn
        self.chat_consumer = chat_consumer.ChatConsumer(
            self.chat_store, event_log=self.log,
            classify_fn=self._classify,
            settings_fn=lambda: {}, poll_interval=0.02)

    def tearDown(self):
        # Stop every consumer while the stop-store seam still points
        # at this test's store: a consumer thread that outlives
        # ``stop()``'s bounded join (abandoned) resolves the seam
        # lazily, and while it is injected the resolution lands here.
        self.dispatcher.stop(timeout=2.0)
        self.chat_consumer.stop(timeout=2.0)
        self.coordinator.stop(timeout=2.0)
        turn_manager_module.manager.cancel_all()
        turn_manager_module.manager.wait_all(timeout=5.0)
        turn_manager_module.manager._turns.clear()
        turn_manager_module.manager._completions.clear()
        # Late stragglers: the bounded ``stop()`` joins above can
        # expire with a consumer thread still running (the drain test
        # blocks a dispatcher pass on a gate on purpose); the service
        # abandons it as a daemon. That straggler can resume at any
        # later point — including after tearDown has returned — and
        # lazily resolve the manager's stop store or the catalogue
        # through ``paths.get_chat_store()``, constructing a store
        # against the real data dir (the ChatStore leak the module
        # guard reports). Closing this test's store and restoring the
        # seams here cannot stop it: the resume time is unbounded.
        # Instead, sandbox the seams FOR THE REST OF THE PROCESS and
        # let ``tearDownModule`` (which runs after every test, and
        # after the last abandoned thread has had its bounded waits)
        # restore them. The sandbox points at a temp-dir db, so any
        # late resolution is closed there by the sweep below or by
        # ``tearDownClass`` — never against ``ralphman/data``. The
        # guard still records the miss (sweeps never clear records),
        # so the module tripwire fails on any leak.
        if not getattr(self.__class__, "_straggler_sandboxed", False):
            self.__class__._straggler_sandboxed = True
            self.__class__._saved_paths_slot = paths.chat_store
            self.__class__._saved_chat_db_file = paths.CHAT_DB_FILE
            paths.chat_store = None
            paths.CHAT_DB_FILE = os.path.join(
                self.tmpdir, "straggler-chats.db")
        turn_manager_module.manager.wait_all(timeout=2.0)
        self.chat_store.close()
        # Sweep: a straggler that resolved the stop-store seam (which
        # still points at the test store until the class-level
        # restore) had its lazily-constructed store closed here; the
        # sandbox slot store is closed too.
        chat_store_guard.close_leaked_stores()
        sandbox_store = paths.chat_store
        if sandbox_store is not None:
            paths.chat_store = None
            sandbox_store.close()
        # Restore the ``paths`` surface this test method may have
        # mutated (the per-test snapshot was taken in setUp BEFORE the
        # test body), but never the two sandbox slots: once the sandbox
        # is active they stay sandboxed for the rest of the process.
        for name in self._PATHS_RESTORE_SKIP:
            self._paths_saved.pop(name, None)
        restore_paths(self._paths_saved)
        for module in (events_log, coord_events_log, dispatcher_events_log,
                       chat_consumer_events_log):
            module.set_default_log(None)
        super().tearDown()

    @classmethod
    def tearDownClass(cls):
        # The straggler sandbox is process-wide (see tearDown): now
        # that every test has finished and the last bounded waits are
        # done, restore the seams and sweep any store a straggler
        # constructed in the meantime. The guard still records the
        # miss, so the module tripwire is unaffected.
        if getattr(cls, "_straggler_sandboxed", False):
            cls._straggler_sandboxed = False
            turn_manager_module.manager._stop_store = None
            chat_store_guard.close_leaked_stores()
            sandbox_store = paths.chat_store
            if sandbox_store is not None:
                paths.chat_store = None
                sandbox_store.close()
            paths.CHAT_DB_FILE = cls._saved_chat_db_file
            cls._saved_chat_db_file = None
            if cls._saved_paths_slot is not None:
                paths.chat_store = cls._saved_paths_slot
            cls._saved_paths_slot = None

    # -- helpers -----------------------------------------------------------

    def _default_classify_fn(self, store, chat_id, settings):
        """The base's inert classification fake: record, succeed."""
        with self.resume_lock:
            self.classify_calls.append(chat_id)
        return True

    def _classify(self, store, chat_id, settings):
        """Resolve ``self.classify_fn`` per attempt (test seam)."""
        return bool(self.classify_fn(store, chat_id, settings))

    def make_chat(self) -> str:
        return self.chat_store.create_chat()["id"]

    def make_card(self, title="Card", column="todo", feature_id=None) -> dict:
        # Every card must be scoped to a feature; when the caller does
        # not supply one, create a fresh ``running`` feature so the
        # card is eligible by default.
        if not feature_id:
            feature_id = self.make_feature(status="running")["id"]
        return self.store.create_card(title, column=column,
                                      feature_id=feature_id)

    def make_feature(self, title="Feature", status="running") -> dict:
        return self.store.create_feature(title, status=status)

    def subscribe(self, chat_id, kind, target_id, condition=None):
        sub_id, error = watch_support.register_subscription(
            self.store, chat_id, kind, target_id, condition)
        self.assertIsNone(error)
        return sub_id

    def subscription(self, sub_id) -> dict:
        with self.store._board() as conn:  # noqa: SLF001
            row = conn.execute(
                "SELECT * FROM watch_subscriptions WHERE id = ?",
                (sub_id,)).fetchone()
        return dict(row)

    def wait_for(self, predicate, timeout: float = 5.0) -> bool:
        return _wait_until(predicate, timeout)
