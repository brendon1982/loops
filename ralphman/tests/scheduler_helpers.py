#!/usr/bin/env python3
"""Shared helpers for the scheduler test modules.

Split out of ``test_scheduler.py`` (goal: split by area, same pattern
as ``chat_engine_helpers.py``). The loop engine is injected as a fake
runner, so no network, no model, and no subprocesses are involved.
"""

from __future__ import annotations

import os
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "migrations"))

try:
    from ralphman import migrations
except ImportError:  # running with ralphman/ itself on sys.path
    import migrations

import board_migrations  # noqa: E402,F401  (registers the schemas)
import events as event_bus_module  # noqa: E402
import events_log  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from db_template import BoardTemplateMixin  # noqa: E402


class FakeResult:
    """Stand-in for ralphman.loop.engine.LoopResult."""

    def __init__(self, status: str, error: str = ""):
        self.status = status
        self.error = error
        self.iterations = 1
        self.final = ""


class FakeRunner:
    """Scripted loop runner: one result per card, in call order.

    Records every call as ``(card_id, cancel_event)``. When a scripted
    result is the string ``"wait"``, the runner blocks until its cancel
    event is set (simulating a loop that observes a user stop), then
    returns status ``stopped``.
    """

    def __init__(self, results):
        self.results = list(results)
        self.calls = []
        self._lock = threading.Lock()

    def __call__(self, card, cancel_event):
        with self._lock:
            self.calls.append((card["id"], cancel_event))
            index = len(self.calls) - 1
        result = self.results[index] if index < len(self.results) \
            else self.results[-1]
        if result == "wait":
            cancel_event.wait(10)
            return FakeResult("stopped")
        return result


class SchedulerTestBase(BoardTemplateMixin, unittest.TestCase):
    # setUp/tearDown come from the shared template harness
    # (db_template.py): one pre-migrated template per class, one copy
    # per test, opened with the test-only ``journal_mode="OFF"`` seam
    # (see ``tools/sqlite_conn.py``). Data isolation is unchanged.

    def setUp(self):
        super().setUp()
        # Point the durable event log at this test's board db (same
        # seam as the board_api tests) so the scheduler's lifecycle
        # publishes land in the throwaway database instead of the real
        # data/board.db.
        events_log.set_default_log(
            events_log.EventLog(self.board_path,
                                journal_mode=self.template_journal_mode))

    def tearDown(self):
        events_log.set_default_log(None)
        super().tearDown()

    def make_todo(self, title: str, position: float = None,
                  feature_id: str = None) -> dict:
        # Every card must be scoped to a feature; when the caller does
        # not supply one, create a fresh ``running`` feature so the
        # card is eligible by default.
        if not feature_id:
            feature_id = self.store.create_feature(
                "Feature", status="running")["id"]
        card = self.store.create_card(title, column="todo",
                                      position=position,
                                      feature_id=feature_id)
        return card

    def subscribe_board(self):
        """Subscribe to the board channel so scheduler lifecycle
        publishes are observable on the bus (the durable log is already
        pointed at this test's db by ``setUp``)."""
        queue_ = event_bus_module.bus.subscribe(events_log.BOARD_CHANNEL)
        self.addCleanup(event_bus_module.bus.unsubscribe,
                        events_log.BOARD_CHANNEL, queue_)
        return queue_

    def subscribe_topic(self, topic: str):
        """Subscribe to a durable topic channel (e.g. ``goal.transition``)
        so scheduler publishes are observable on the bus."""
        queue_ = event_bus_module.bus.subscribe(topic)
        self.addCleanup(event_bus_module.bus.unsubscribe, topic, queue_)
        return queue_

    def collect_board_events(self, queue_, timeout: float = 5.0) -> list:
        """Collect board events until the timeout hits.

        Exits early once the queue has been quiet for a full settle
        window (no new event for ``settle`` seconds): the slow tests
        previously burned the whole timeout draining queues whose
        events had all arrived. The window only skips *waiting* — an
        event still in the queue is drained first, so no observable
        event is dropped.
        """
        events = []
        deadline = time.time() + timeout
        settle = 0.1
        quiet_since = None
        while time.time() < deadline:
            try:
                events.append(queue_.get_nowait())
                quiet_since = None
            except Exception:
                if quiet_since is None:
                    quiet_since = time.time()
                elif time.time() - quiet_since >= settle:
                    break
                time.sleep(0.01)
        # Drain anything that arrived during the settle window.
        while True:
            try:
                events.append(queue_.get_nowait())
            except Exception:
                break
        return events

    def wait_for(self, predicate, timeout: float = 5.0) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            if predicate():
                return True
            time.sleep(0.01)
        return False

    def _wait_idle(self, scheduler, cycles: int = 5,
                   timeout: float = 5.0) -> bool:
        """Wait until ``cycles`` idle poll cycles have elapsed.

        An idle cycle is one where the scheduler found no eligible card
        and slept for ``poll_interval``. The count is derived from the
        scheduler's own ``_stop_event.wait`` calls (the sleep at the
        bottom of each idle iteration of ``_run``), so it advances even
        when every todo card is blocked and no pick hook is consulted.
        Test-only: wraps an existing attribute, no production change.
        """
        if not hasattr(scheduler, "_test_idle_count"):
            scheduler._test_idle_count = 0
            real_wait = scheduler._stop_event.wait

            def counting_wait(t=None):
                scheduler._test_idle_count += 1
                return real_wait(t)

            scheduler._stop_event.wait = counting_wait
        deadline = time.time() + timeout
        while time.time() < deadline:
            if scheduler._test_idle_count >= cycles:
                return True
            time.sleep(0.01)
        return False
