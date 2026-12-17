#!/usr/bin/env python3
"""Shared fixtures for the consumer shutdown test modules.

The durable-queue consumers (watch dispatcher, pipeline consumer,
chat consumer) and the coordinator's
housekeeping loop must drain cleanly inside ``shutdown_all()``:

* every consumer's ``stop()`` is bounded — a consumer that ignores its
  stop event is abandoned (logged), never waited on forever;
* the drain happens BEFORE the stores close, so no consumer is
  mid-transaction on board.db or a chat db when the connections close;
* a pipeline run cancelled by shutdown leaves its run row ``running``
  (startup recovery owns the outcome — the shutdown path
  never writes a ``stopped`` result);
* a subscription fired mid-shutdown stays in a recoverable state
  (``fired`` with the startup replay, or ``pending``);
* a classification job interrupted mid-flight stays retryable (the
  ``claim_classification`` guard prevents double-processing);
* ``shutdown_all()`` is idempotent: the signal path and the atexit
  backstop drain each consumer exactly once.

The agent runner is injected as a fake (the pipeline-cancel test uses
the real :func:`ralphman.agent.runner.run_agent` with a fake chat
client and a real ``run_command`` subprocess), so no network and no
model are involved.

This module holds the shared test base class and the module aliases
the shutdown path's consumers actually use; the per-area tests live in
``test_consumer_shutdown_dispatcher.py``,
``test_consumer_shutdown_pipeline.py`` and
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

import board_migrations  # noqa: E402,F401  (registers the schemas)
import chat_migrations  # noqa: E402,F401  (registers the schemas)
import chat_classifier  # noqa: E402
import chat_consumer  # noqa: E402
import chat_engine  # noqa: E402
import coordinator as coordinator_module  # noqa: E402
import events_log  # noqa: E402
import paths  # noqa: E402
import pipeline_consumer  # noqa: E402
import processes  # noqa: E402
import turns as turn_manager_module  # noqa: E402
import watch_dispatcher  # noqa: E402
from chats import ChatStore  # noqa: E402
from watch_dispatcher import WatchDispatcher  # noqa: E402
from tools import watch_support  # noqa: E402

# ``coordinator`` imports the package-qualified ``ralphman.events_log``
# (its try-branch succeeds whenever the parent dir is importable), so
# the top-level ``events_log`` and the coordinator's module can be two
# distinct module objects with separate ``_default_log`` globals (the
# dual-import pattern ``test_coordinator.py`` documents). Alias the
# objects the shutdown path's consumers actually use.
coord_events_log = coordinator_module.events_log  # noqa: E402
pipeline_events_log = pipeline_consumer.events_log  # noqa: E402
dispatcher_events_log = watch_dispatcher.events_log  # noqa: E402
chat_consumer_classifier = chat_consumer.chat_classifier  # noqa: E402
chat_consumer_events_log = chat_consumer.events_log  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from db_template import BoardTemplateMixin  # noqa: E402
from waiting import wait_until  # noqa: E402
from coordinator import Coordinator  # noqa: E402
from pipeline_consumer import PipelineConsumer  # noqa: E402

# Canonical snapshot list: every mutable ``paths`` attribute (see
# ``paths_snapshot.py``).
from paths_snapshot import PATH_ATTRS as _PATH_ATTRS  # noqa: E402


from waiting import wait_until as _wait_until  # noqa: E402
from shared import chat_store_guard  # noqa: E402


class ConsumerShutdownTestBase(BoardTemplateMixin, unittest.TestCase):
    # The consumers' threads and the turn workers touch the board
    # database concurrently: keep the production WAL default (the same
    # rule ``test_coordinator.py`` documents).
    template_journal_mode = None

    def setUp(self):
        super().setUp()
        # The durable event log points at this test's board
        # db, aliased into every module object the consumers use.
        self.log = events_log.EventLog(self.board_path)
        for module in (events_log, coord_events_log, pipeline_events_log,
                       dispatcher_events_log, chat_consumer_events_log):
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
        # A non-empty review pipeline: the shutdown tests exercise
        # the in-flight agent run (review step + consolidation), so
        # the pipeline must not resolve to the empty no-op round.
        self.settings = {
            "reviewPipeline": [
                {"name": "lint", "systemPrompt": "Check the lint."},
            ],
        }
        self.coordinator = Coordinator(
            self.store, agent_runner=self._fake_runner(),
            settings_provider=lambda: self.settings,
            board_path=self.board_path, workspace=self.tmpdir,
            refresh_interval=0.02)
        self.consumer = PipelineConsumer(
            self.coordinator, event_log=self.log, poll_interval=0.02)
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
        # Never leave a consumer thread or a set shutdown flag behind.
        self.dispatcher.stop(timeout=2.0)
        self.consumer.stop(timeout=2.0)
        self.chat_consumer.stop(timeout=2.0)
        self.coordinator.stop(timeout=2.0)
        turn_manager_module.manager.cancel_all()
        turn_manager_module.manager.wait_all(timeout=5.0)
        turn_manager_module.manager._turns.clear()
        turn_manager_module.manager._completions.clear()
        # Late stragglers: the dispatcher and turn-worker threads can
        # resolve the manager's stop store through
        # ``paths.get_chat_store()`` (the production catalogue) while a
        # drain is still finishing, after this test's store is about to
        # close. Close any such store now so its flush thread cannot
        # outlive the test — the guard still records the miss.
        chat_store_guard.close_leaked_stores()
        turn_manager_module.manager._stop_store = self._orig_stop_store
        self.chat_store.close()
        for module in (events_log, coord_events_log, pipeline_events_log,
                       dispatcher_events_log, chat_consumer_events_log):
            module.set_default_log(None)
        super().tearDown()

    # -- helpers -----------------------------------------------------------

    def _default_classify_fn(self, store, chat_id, settings):
        """The base's inert classification fake: record, succeed."""
        with self.resume_lock:
            self.classify_calls.append(chat_id)
        return True

    def _classify(self, store, chat_id, settings):
        """Resolve ``self.classify_fn`` per attempt (test seam)."""
        return bool(self.classify_fn(store, chat_id, settings))

    def _fake_runner(self):
        """A no-op agent runner (the pipeline-cancel test overrides it)."""
        def runner(goal_text, instructions, sink, settings, cancel_event,
                   **kwargs):
            class Result:
                status = "complete"
                error = ""
                iterations = 1
                steps = 1
            return Result()
        return runner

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
