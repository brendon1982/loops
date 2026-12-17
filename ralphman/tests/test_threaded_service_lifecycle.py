#!/usr/bin/env python3
"""Gap-closing lifecycle tests for the threaded services.

Two branches of the shared thread-lifecycle machinery were untested
before the base-class extraction:

1. **The abandonment branch** — ``stop()`` logs "thread still running
   after the bounded drain ... abandoning it" when the thread survives
   the bounded join. No test asserted this branch fires. The
   :class:`AbandonmentTest` below drives a real service (the chat
   consumer) whose work function blocks past the timeout and asserts
   ``stop()`` returns bounded and the abandonment message is logged.
2. **The lifecycle unit tests** — "start twice is a no-op" and the
   ``is_running`` False/True/False sequence had no direct per-service
   test. :class:`LifecycleSequenceTest` covers all four services that
   share the machinery (chat consumer, pipeline consumer, log
   exporter, watch dispatcher).

These tests are the regression guards for the base class: they must
pass against the pre-refactor code AND after the migration.

Run with:  python -m unittest ralphman.tests.test_threaded_service_lifecycle -v
"""

from __future__ import annotations

import io
import os
import sys
import threading
import time
import unittest
from contextlib import redirect_stderr

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "migrations"))

try:
    from ralphman import migrations  # noqa: F401
except ImportError:  # running with ralphman/ itself on sys.path
    import migrations

# Per-module guards (network + chat-store flush), installed below.
from shared import chat_store_guard, network_guard  # noqa: E402


def setUpModule():
    """Install both per-module guards (network + chat-store flush)."""
    network_guard.setUpModule()
    chat_store_guard.setUpModule()


def tearDownModule():
    """Uninstall both per-module guards; the store guard reports leaks."""
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()


import board_migrations  # noqa: E402,F401  (registers the schemas)
import chat_consumer  # noqa: E402
import events_log  # noqa: E402
import log_exporter  # noqa: E402
import pipeline_consumer  # noqa: E402
import turns as turn_manager_module  # noqa: E402
import watch_dispatcher  # noqa: E402
from chats import ChatStore  # noqa: E402
from watch_dispatcher import WatchDispatcher  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from db_template import BoardTemplateMixin  # noqa: E402


def _wait_until(predicate, timeout=5.0, interval=0.01):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return predicate()


class AbandonmentTest(BoardTemplateMixin, unittest.TestCase):
    """The bounded-drain abandonment branch fires and stop() stays bounded."""

    # The consumers' threads touch the board database concurrently:
    # keep the production WAL default (the db_template rule).
    template_journal_mode = None

    def setUp(self):
        super().setUp()
        self.log = events_log.EventLog(self.board_path)
        events_log.set_default_log(self.log)
        self.chat_store = ChatStore(
            os.path.join(self.tmpdir, "chats.db"), journal_mode=None)

    def tearDown(self):
        events_log.set_default_log(None)
        self.chat_store.close()
        super().tearDown()

    def test_stop_abandons_a_thread_that_ignores_the_stop_event(self):
        # A work function that blocks past the drain timeout: the
        # consumer thread cannot observe the stop event in time, so
        # stop() must (a) return within the bounded grace period,
        # (b) log the abandonment message, and (c) clear the thread.
        release = threading.Event()
        entered = threading.Event()

        def blocking_consume_once():
            entered.set()
            release.wait(timeout=10)
            return 0

        consumer = chat_consumer.ChatConsumer(
            self.chat_store, event_log=self.log,
            classify_fn=lambda store, chat_id, settings: True,
            poll_interval=0.01)
        consumer.consume_once = blocking_consume_once
        consumer.start()
        self.assertTrue(entered.wait(timeout=5),
                        "the work function never started")
        stderr = io.StringIO()
        started = time.monotonic()
        try:
            with redirect_stderr(stderr):
                consumer.stop(timeout=0.2)
        finally:
            release.set()
            consumer.stop(timeout=5)
        elapsed = time.monotonic() - started
        # Bounded: stop() returned right after the grace period, not
        # after the 10s block.
        self.assertLess(elapsed, 5.0)
        output = stderr.getvalue()
        self.assertIn("thread still running after the bounded drain",
                      output)
        self.assertIn("abandoning it", output)
        # The thread reference is cleared under the lock.
        self.assertIsNone(consumer._thread)  # noqa: SLF001

    def test_stop_does_not_log_abandonment_when_the_thread_drains(self):
        # The well-behaved path: the thread observes the stop event and
        # exits within the grace period — no abandonment message.
        consumer = chat_consumer.ChatConsumer(
            self.chat_store, event_log=self.log,
            classify_fn=lambda store, chat_id, settings: True,
            poll_interval=0.01)
        consumer.start()
        self.assertTrue(_wait_until(lambda: consumer.is_running))
        stderr = io.StringIO()
        with redirect_stderr(stderr):
            consumer.stop(timeout=2.0)
        self.assertNotIn("abandoning it", stderr.getvalue())
        self.assertFalse(consumer.is_running)


class LifecycleSequenceTest(BoardTemplateMixin, unittest.TestCase):
    """is_running False/True/False and start-twice-is-a-no-op, per service."""

    template_journal_mode = None

    def setUp(self):
        super().setUp()
        self.log = events_log.EventLog(self.board_path)
        events_log.set_default_log(self.log)
        self.chat_store = ChatStore(
            os.path.join(self.tmpdir, "chats.db"), journal_mode=None)

    def tearDown(self):
        events_log.set_default_log(None)
        self.chat_store.close()
        super().tearDown()

    def _services(self):
        """Build one instance of every shared-machinery service."""
        return [
            ("chat-consumer", chat_consumer.ChatConsumer(
                self.chat_store, event_log=self.log,
                classify_fn=lambda store, chat_id, settings: True,
                poll_interval=0.01)),
            ("pipeline-consumer", pipeline_consumer.PipelineConsumer(
                None, event_log=self.log, poll_interval=0.01)),
            ("log-exporter", log_exporter.LogExporter(
                self.store, target_root=os.path.join(self.tmpdir, ".ralph"),
                poll_interval=0.01)),
            ("watch-dispatcher", WatchDispatcher(
                self.store, self.chat_store, event_log=self.log,
                turn_manager=turn_manager_module.manager,
                resume_fn=lambda chat_id: None, poll_interval=0.01)),
        ]

    def test_is_running_sequence_and_start_twice_is_a_no_op(self):
        for name, service in self._services():
            with self.subTest(service=name):
                try:
                    # False before start.
                    self.assertFalse(service.is_running, name)
                    service.start()
                    self.assertTrue(
                        _wait_until(lambda: service.is_running),
                        "%s never started" % name)
                    thread = service._thread  # noqa: SLF001
                    # Start twice is a no-op: the same thread survives.
                    service.start()
                    self.assertIs(service._thread, thread,  # noqa: SLF001
                                  "%s: start() replaced the thread" % name)
                    service.stop(timeout=2.0)
                    # False after stop.
                    self.assertFalse(service.is_running, name)
                finally:
                    service.stop(timeout=2.0)

    def test_stop_without_start_is_safe(self):
        for name, service in self._services():
            with self.subTest(service=name):
                service.stop(timeout=2.0)  # must not raise
                self.assertFalse(service.is_running, name)


if __name__ == "__main__":
    unittest.main()