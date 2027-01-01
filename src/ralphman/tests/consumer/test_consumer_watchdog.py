#!/usr/bin/env python3
"""Tests for the consumer liveness watchdog.

Covers the goal's four test requirements:

* **Revival** — a consumer thread killed artificially (the thread
  reference cleared, simulating any death outside the ack-hardened pass
  policy) is restarted by the watchdog within one interval, and the
  queued job published before the death is processed after the restart
  (the cursor state lives in the durable log — no row is skipped).
* **Deliberate stop** — a service stopped through ``stop()`` (stop
  event set, deregistered) is NOT restarted.
* **Rate limiting** — a service that keeps dying is restarted at most
  once per interval (no restart storm), with escalating logging.
* **Registry hygiene** — ``stop()`` deregisters the service (no leak
  across test classes); ``reset_watchdog_state()`` is the test seam.

Run with:  python -m unittest ralphman.tests.consumer.test_consumer_watchdog -v
"""

from __future__ import annotations

import logging
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest

sys_path_hack = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..")
sys.path.insert(0, sys_path_hack)
sys.path.insert(0, os.path.join(sys_path_hack, "migrations"))

# Per-module guards (network + chat-store flush), installed below.
from ralphman.shared.testing import FakeClock  # noqa: E402
from ralphman.shared import chat_store_guard, network_guard  # noqa: E402


def setUpModule():
    """Install both per-module guards (network + chat-store flush)."""
    network_guard.setUpModule()
    chat_store_guard.setUpModule()


def tearDownModule():
    """Uninstall both per-module guards; the store guard reports leaks."""
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()


import ralphman.events_log  # noqa: E402
events_log = ralphman.events_log  # noqa: F811
# The watchdog's stuck-chat sweep publishes through the dual-import
# pattern (``from ralphman import events_log``), so the package-qualified
# twin module is a distinct object with its own ``_default_log`` global.
# The test base must set the default on both aliases (see
# ``coordinator_helpers.py`` for the pattern).
_pkg_events_log = sys.modules.get("ralphman.events_log")  # noqa: E402

import ralphman.paths  # noqa: E402
paths = ralphman.paths  # noqa: F811
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from paths_snapshot import PathsSnapshotMixin  # noqa: E402
from db_template import PathsTemplateMixin  # noqa: E402
from waiting import wait_until as _wait_until  # noqa: E402

from ralphman.consumers import chat as chat_consumer  # noqa: E402# Import the watchdog through the canonical package name: the liveness
# registry lives in ``ralphman.consumers.watchdog``, and a bare import
# would create a second module object with a separate registry.
from ralphman.consumers import watchdog as consumer_watchdog  # noqa: E402
from ralphman.consumers.watchdog import (  # noqa: E402
    WATCHDOG_INTERVAL,
    ConsumerWatchdog,
    deregister_service,
    registered_services,
    reset_watchdog_state,
    run_watchdog_pass,
    watchdog_status,
)
from ralphman.events_log.contract import make_chat_classify  # noqa: E402



class _FakeStore:
    """The chat-store seam: every claim succeeds."""

    def __init__(self):
        self.claimed = []

    def claim_classification(self, chat_id):
        self.claimed.append(chat_id)
        return True


class WatchdogTestCase(PathsTemplateMixin, PathsSnapshotMixin,
                       unittest.TestCase):
    """Shared fixture: a real durable log + a fast-polling consumer.

    ``PathsSnapshotMixin`` snapshots every mutable ``paths`` attribute
    before ``setUp`` and restores it after ``tearDown``; ``setUp`` then
    reconfigures ``paths`` into the temp dir so the watchdog's
    stuck-chat sweep (``paths.get_chat_store()``) resolves a throwaway
    catalogue instead of the real ``ralphman/data/chats.db``.

    ``PathsTemplateMixin`` builds one pre-migrated board template per
    class (``setUpClass``); each test moves its per-test template copy
    onto ``tmpdir/board.db`` instead of running the migration per test.
    """

    def setUp(self):
        # Class-level template directory + per-test copy (template
        # mixin); snapshot first so the template-backed
        # ``paths`` swap is captured for restoration.
        super().setUp()
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-watchdog-")
        # Keep every lazily-resolved store, settings file and log path
        # inside the temp dir: the real data directory is never touched.
        # The template copy (already migrated) lands at ``db_path``
        # directly, so the durable log and the ``paths`` board store
        # share one pre-migrated file; ``journal_mode`` comes from the
        # module-level test-only seam (see ``tools/support/sqlite_conn.py``).
        self.db_path = os.path.join(self.tmpdir, "board.db")
        self.configure_paths(paths, root=self.tmpdir,
                             data_dir=os.path.join(self.tmpdir, "data"),
                             board_file=self.db_path)
        self.log = events_log.EventLog(self.db_path,
                                       journal_mode=self.template_journal_mode)
        events_log.set_default_log(self.log)
        # The package-qualified twin (bound by the sweep's dual-import)
        # needs the same default log, otherwise its publishes lazily
        # create a default log over the real data/board.db.
        if _pkg_events_log is not None:
            _pkg_events_log.set_default_log(self.log)
        reset_watchdog_state()
        self.services = []

    def tearDown(self):
        # Every service this test started is stopped (deregistered)
        # before the registry is cleared: no leak across test classes.
        for service in self.services:
            service.stop(timeout=2.0)
        # The watchdog's stuck-chat sweep resolves the chat store
        # through ``paths.get_chat_store()``; any such lazily-built
        # store is closed now (before the temp dir goes away) so its
        # flush thread cannot outlive the test. The guard still
        # records the miss.
        chat_store_guard.close_leaked_stores()
        events_log.set_default_log(None)
        if _pkg_events_log is not None:
            _pkg_events_log.set_default_log(None)
        reset_watchdog_state()
        shutil.rmtree(self.tmpdir, ignore_errors=True)
        # Snapshot restore (PathsSnapshotMixin) and the per-test
        # template-copy cleanup (PathsTemplateMixin).
        super().tearDown()

    def _consumer(self, classify_fn=None, poll_interval=0.01):
        store = _FakeStore()
        consumer = chat_consumer.ChatConsumer(
            store, event_log=self.log, classify_fn=classify_fn,
            poll_interval=poll_interval)
        self.services.append(consumer)
        return consumer

    def _kill_thread(self, service):
        """Simulate a thread death: clear the thread reference.

        The old thread is a daemon still blocked on its stop-event
        wait (the stop event stays UNSET — the service was NOT
        deliberately stopped, so the watchdog must revive it). It is
        orphaned, not joined: joining a wanted thread would block for
        the full timeout, and the orphan exits on the next ``stop()``
        (tearDown), which signals the shared stop event. The restart
        spawns a fresh thread; the orphan's next poll finds no rows
        (the restarted thread owns the cursor), so no job is processed
        twice.
        """
        service._thread = None  # noqa: SLF001


class RevivalTests(WatchdogTestCase):
    """A dead consumer thread is restarted and the queue drains."""

    def test_dead_thread_is_restarted_and_the_queued_job_is_processed(self):
        classified = []
        # The consumer calls the seam as (store, chat_id, settings) and
        # treats a falsy return as a failed attempt (retry + dead-letter).
        consumer = self._consumer(
            classify_fn=lambda store, chat_id, settings:
            classified.append(chat_id) or True)
        consumer.start()
        self.assertTrue(_wait_until(lambda: consumer.is_running))
        self.assertIn(consumer._thread_name,  # noqa: SLF001
                      [s._thread_name for s in registered_services()])  # noqa: SLF001
        # A job published BEFORE the death: the restart must not skip
        # it. Published only after the consumer is up so the pre-death
        # thread cannot drain it first (the kill helper orphans the old
        # thread, which keeps polling until the next stop).
        self.log.publish(events_log.CHAT_CLASSIFY_TOPIC,
                         events_log.CHAT_CLASSIFY_TOPIC,
                         make_chat_classify("chat-1"), bus=None)
        # Kill the thread artificially.
        self._kill_thread(consumer)
        self.assertFalse(consumer.is_running)
        # One immediate pass revives it (the startup-hygiene path).
        restarted = run_watchdog_pass()
        self.assertEqual(restarted, [consumer._thread_name])  # noqa: SLF001
        self.assertTrue(_wait_until(lambda: consumer.is_running),
                        "the watchdog never restarted the consumer")
        # The queued job is processed after the restart: the cursor
        # state lives in the durable log, so no row was skipped. The
        # orphaned pre-death thread may also have grabbed the row
        # (at-least-once), so the assertion is "processed at least
        # once", not "exactly once".
        # Wait on the durable cursor, not on the classify callback:
        # the handler appends to ``classified`` BEFORE the ack commits
        # the cursor, so observing the callback first races the ack
        # write (the cursor can still read 0 a moment later under
        # load). The cursor is the assertion target, so it is the
        # thing to poll for; the callback list is then guaranteed to
        # contain the job (the ack only happens after the handler ran).
        self.assertTrue(
            _wait_until(
                lambda: self.log.get_cursor(
                    chat_consumer.CONSUMER_NAME) == 1),
            "the restarted consumer never processed the job")
        self.assertIn("chat-1", classified)
        # The verdict is observable.
        status = watchdog_status()
        self.assertEqual(status["restarts"], 1)
        self.assertEqual(
            status["bySubsystem"][consumer._thread_name], 1)  # noqa: SLF001
        self.assertIsNotNone(status["lastRestartAt"])

    def test_watchdog_thread_passes_revive_a_dead_consumer(self):
        """The dedicated watchdog thread (not just the manual pass)
        revives a dead consumer within one interval."""
        consumer = self._consumer()
        consumer.start()
        self.assertTrue(_wait_until(lambda: consumer.is_running))
        watchdog = ConsumerWatchdog(poll_interval=0.05)
        watchdog.start()
        self.services.append(watchdog)
        try:
            self._kill_thread(consumer)
            self.assertTrue(_wait_until(lambda: consumer.is_running,
                                        timeout=WATCHDOG_INTERVAL + 3.0),
                            "the watchdog thread never restarted the "
                            "consumer within one interval")
        finally:
            watchdog.stop(timeout=2.0)
        # The watchdog never watches itself.
        self.assertNotIn(consumer_watchdog.WATCHDOG_THREAD_NAME,
                         [s._thread_name for s in registered_services()])  # noqa: SLF001


class DeliberateStopTests(WatchdogTestCase):
    """A deliberately stopped service is never restarted."""

    def test_stopped_service_is_not_restarted(self):
        consumer = self._consumer()
        consumer.start()
        self.assertTrue(_wait_until(lambda: consumer.is_running))
        consumer.stop(timeout=2.0)
        self.assertFalse(consumer.is_running)
        # Deregistered on stop: the watchdog does not even see it.
        self.assertNotIn(consumer._thread_name,  # noqa: SLF001
                         [s._thread_name for s in registered_services()])  # noqa: SLF001
        self.assertEqual(run_watchdog_pass(), [])
        self.assertFalse(consumer.is_running)
        self.assertEqual(watchdog_status()["restarts"], 0)

    def test_dead_thread_with_stop_event_set_is_not_restarted(self):
        """The intent marker: a thread that died while the stop event
        was set (a shutdown race) is left dead."""
        consumer = self._consumer()
        consumer.start()
        self.assertTrue(_wait_until(lambda: consumer.is_running))
        consumer._stop_event.set()  # noqa: SLF001
        self._kill_thread(consumer)
        self.assertEqual(run_watchdog_pass(), [])
        self.assertFalse(consumer.is_running)


class RateLimitTests(WatchdogTestCase):
    """Repeated deaths are rate-limited: no restart storm."""

    def test_repeated_deaths_restart_at_most_once_per_interval(self):
        consumer = self._consumer()
        consumer.start()
        self.assertTrue(_wait_until(lambda: consumer.is_running))
        # Death 1: restarted immediately.
        self._kill_thread(consumer)
        self.assertEqual(run_watchdog_pass(),
                         [consumer._thread_name])  # noqa: SLF001
        self.assertTrue(_wait_until(lambda: consumer.is_running))
        # Death 2 within the same interval: rate-limited, no restart.
        # (The restart above already consumed this interval's slot.)
        self._kill_thread(consumer)
        self.assertEqual(run_watchdog_pass(), [])
        self.assertFalse(consumer.is_running)
        # ... and again: still rate-limited (no storm).
        self.assertEqual(run_watchdog_pass(), [])
        self.assertFalse(consumer.is_running)
        # After the interval elapses, the next pass restarts the dead
        # thread (the rate-limit gate is time-based, not death-based).
        # The rate-limit gate reads its time from the module clock
        # seam; a virtual clock expires the interval instantly instead
        # of really sleeping for WATCHDOG_INTERVAL. The virtual clock
        # starts at the current steady time so the already-recorded
        # restart timestamp sits behind it (FakeClock's base is shared
        # with the real one at test setup).
        virtual = FakeClock(time.monotonic())
        consumer_watchdog.set_clock(virtual)
        self.addCleanup(consumer_watchdog.set_clock, None)
        virtual.advance(WATCHDOG_INTERVAL + 0.05)
        self.assertEqual(run_watchdog_pass(),
                         [consumer._thread_name])  # noqa: SLF001
        self.assertTrue(_wait_until(lambda: consumer.is_running))
        # The escalating log line carries the restart count.
        status = watchdog_status()
        self.assertEqual(
            status["bySubsystem"][consumer._thread_name], 2)  # noqa: SLF001

    def test_escalating_log_on_repeated_deaths(self):
        consumer = self._consumer()
        consumer.start()
        self.assertTrue(_wait_until(lambda: consumer.is_running))
        # Same clock-seam trick as the rate-limit test: the interval
        # expires virtually instead of a real WATCHDOG_INTERVAL sleep
        # (virtual base = current steady time, same as there).
        virtual = FakeClock(time.monotonic())
        consumer_watchdog.set_clock(virtual)
        self.addCleanup(consumer_watchdog.set_clock, None)
        with self.assertLogs("ralphman.consumer-watchdog",
                             level="CRITICAL") as captured:
            self._kill_thread(consumer)
            run_watchdog_pass()
            virtual.advance(WATCHDOG_INTERVAL + 0.05)
            self._kill_thread(consumer)
            run_watchdog_pass()
        records = [r for r in captured.records
                   if "restarting it" in r.getMessage()]
        self.assertEqual(len(records), 2)
        self.assertIn("restart #1", records[0].getMessage())
        self.assertIn("restart #2", records[1].getMessage())


class RegistryTests(WatchdogTestCase):
    """Registry hygiene: register on start, deregister on stop."""

    def test_registry_deregisters_on_stop(self):
        consumer = self._consumer()
        self.assertEqual(registered_services(), [])
        consumer.start()
        self.assertTrue(_wait_until(lambda: consumer.is_running))
        self.assertIn(consumer._thread_name,  # noqa: SLF001
                      [s._thread_name for s in registered_services()])  # noqa: SLF001
        consumer.stop(timeout=2.0)
        self.assertNotIn(consumer._thread_name,  # noqa: SLF001
                         [s._thread_name for s in registered_services()])  # noqa: SLF001
        # Deregistering twice is safe (idempotent).
        deregister_service(consumer)

    def test_registry_is_safe_under_concurrent_start_stop(self):
        """Concurrent start/stop of several services never corrupts
        the registry (one lock guards it)."""
        services = [self._consumer() for _ in range(4)]
        errors = []

        def churn(service):
            try:
                for _ in range(20):
                    service.start()
                    service.stop(timeout=2.0)
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [threading.Thread(target=churn, args=(s,))
                   for s in services]
        for t in threads:
            t.start()
        for t in threads:
            t.join(10)
        self.assertEqual(errors, [])
        # Every service ended stopped and deregistered.
        self.assertEqual(registered_services(), [])


if __name__ == "__main__":
    unittest.main()
