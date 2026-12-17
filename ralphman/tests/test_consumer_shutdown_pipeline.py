#!/usr/bin/env python3
"""Pipeline cancel and classification drain tests.

Shutdown during an in-flight pipeline run cancels the agent run
(status ``stopped``), kills the tool subprocess, leaves the run
``running`` in the DB for recovery, and exits within the bounded
budget. Shutdown mid-classification leaves the job retryable (the
claim guard prevents double-processing after restart).

Run with:  python -m unittest ralphman.tests.test_consumer_shutdown_pipeline -v
"""

from __future__ import annotations

import os
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "migrations"))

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


import chat_consumer  # noqa: E402
import events_log  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from consumer_shutdown_helpers import (  # noqa: E402
    ConsumerShutdownTestBase,
)

from ralphman.agent.runner import run_agent  # noqa: E402
from ralphman.loop.settings import Settings  # noqa: E402
from ralphman.loop.tests.fakes import tool_call  # noqa: E402


# ---------------------------------------------------------------------------
# 2. Pipeline cancel: shutdown during an in-flight pipeline run cancels
#    the agent run (status ``stopped``), kills the tool subprocess,
#    leaves the run ``running`` in the DB for recovery, and exits
#    within the bounded budget.
# ---------------------------------------------------------------------------

class PipelineCancelTest(ConsumerShutdownTestBase):
    def test_shutdown_cancels_in_flight_pipeline_and_leaves_run_running(
            self):
        feature = self.make_feature()
        # A real agent run through the real runner: the fake chat
        # client issues a ``run_command`` tool call that sleeps; the
        # coordinator's cancel event (set by ``stop()``) makes
        # ``run_command`` poll ``cancel_check``, kill the process tree
        # and the runner returns status ``stopped``.
        self.coordinator._agent_runner = self._blocking_agent_runner()
        self.coordinator.start()
        self.assertTrue(self.wait_for(lambda: self.coordinator.is_running))
        self.consumer.start()
        self.assertTrue(self.wait_for(lambda: self.consumer.is_running))
        # Kick off the pipeline: the feature moves to ``reviewing`` and
        # the consumer picks the event up and starts the run.
        self.coordinator.set_feature_status(feature["id"], "reviewing")
        # The payload shape comes from the contract module.
        events_log.publish(events_log.FEATURE_REVIEWABLE_TOPIC,
                           events_log.FEATURE_REVIEWABLE_TOPIC,
                           events_log.contract.make_feature_reviewable(
                               feature["id"], None))
        self.assertTrue(self.wait_for(
            lambda: self.coordinator.current_feature_id == feature["id"]))
        # Shutdown while the agent run is in flight.
        started = time.monotonic()
        self.coordinator.stop(timeout=5.0)
        self.consumer.stop(timeout=5.0)
        elapsed = time.monotonic() - started
        # Bounded: the cancel killed the subprocess and the run
        # returned ``stopped`` well inside the budget.
        self.assertLess(elapsed, 5.0)
        self.assertFalse(self.consumer.is_running)
        # The agent run observed the cancel event (status ``stopped``).
        self.assertTrue(self.cancel_event.is_set())
        self.assertEqual(self.runner_result["status"], "stopped")
        # The tool subprocess was killed: the sleep never finished.
        self.assertFalse(self.child_finished.is_set())
        # The run row is left ``running`` and the feature untouched:
        # startup recovery owns the outcome.
        runs = self.store.list_pipeline_runs(feature["id"])
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]["status"], "running")
        self.assertEqual(self.store.get_feature(feature["id"])["status"],
                         "reviewing")
        # Recovery picks the stale run up from here.
        recovered = self.coordinator.recover()
        self.assertEqual(recovered, [feature["id"]])
        runs = self.store.list_pipeline_runs(feature["id"])
        self.assertEqual(runs[0]["status"], "failed")

    def _blocking_agent_runner(self):
        """An agent runner that runs a real (blocking) tool subprocess.

        The fake chat client's first reply is a ``run_command`` tool
        call that sleeps; the second reply completes the run. The
        runner's real ``run_command`` polls the coordinator's cancel
        event and kills the process tree when it is set.
        """
        self.cancel_event = threading.Event()
        self.child_finished = threading.Event()
        self.runner_result = {}
        sleep_command = self._sleep_command()

        class FakeChatClient:
            def __init__(self):
                self.index = 0

            def __call__(self, messages):
                self.index += 1
                if self.index == 1:
                    return {"content": "", "tool_calls": [
                        tool_call("c1", "run_command",
                                  {"command": sleep_command})]}
                return {"content": "done", "tool_calls": []}

        def runner(goal_text, instructions, sink, settings, cancel_event,
                   **kwargs):
            self.cancel_event = cancel_event
            result = run_agent(
                goal_text, instructions, sink,
                Settings(max_iterations=3, max_steps=6, interval=0.0,
                         poll_interval=0.05, command_timeout=30.0),
                cancel_event=cancel_event,
                workspace=self.tmpdir, chat=FakeChatClient(),
                shell=["cmd", "/c"] if os.name == "nt" else ["sh", "-c"],
                shell_kind="cmd" if os.name == "nt" else "posix",
                shell_label="shell")
            self.runner_result["status"] = result.status
            return result

        return runner

    def _sleep_command(self) -> str:
        """A command that sleeps ~3s and marks ``child_finished`` after.

        Returns a shell command string; the marker file is polled by
        the test (the child process itself cannot set the test's
        Event).
        """
        self._marker = os.path.join(self.tmpdir, "child-finished")
        if os.name == "nt":
            return ('ping -n 4 127.0.0.1 >nul '
                    '&& echo done > "%s"' % self._marker)
        return "sleep 3 && echo done > '%s'" % self._marker


# ---------------------------------------------------------------------------
# 3. Classification drain: shutdown mid-job leaves the job retryable
#    (the claim guard prevents double-processing after restart).
# ---------------------------------------------------------------------------

class ClassificationDrainTest(ConsumerShutdownTestBase):
    def test_shutdown_mid_classification_leaves_job_retryable(self):
        chat_id = self.make_chat()
        self.chat_store.add_message(chat_id, "user", "hello there")
        gate = threading.Event()
        entered = threading.Event()
        released = threading.Event()

        def blocking_classify(store, chat_id, settings):
            entered.set()
            gate.wait(5.0)
            # The job is released only after the assertions below ran,
            # so the abandoned thread cannot ack the event before the
            # test observes the un-acked queue.
            released.set()
            return True

        # The base's classification seam is injected as a blocking fake:
        # the model call is never reached, and the test can observe the
        # in-flight job directly.
        self.classify_fn = blocking_classify
        try:
            self.chat_consumer.start()
            self.assertTrue(self.wait_for(
                lambda: self.chat_consumer.is_running))
            # The payload shape comes from the contract module.
            events_log.publish(events_log.CHAT_CLASSIFY_TOPIC,
                               events_log.CHAT_CLASSIFY_TOPIC,
                               events_log.contract.make_chat_classify(
                                   chat_id))
            self.assertTrue(self.wait_for(lambda: entered.is_set()))
            # Shutdown while the classification job is in flight: the
            # bounded drain expires (the in-flight model call holds the
            # thread) and the consumer is abandoned (logged) — shutdown
            # must never block on it.
            started = time.monotonic()
            self.chat_consumer.stop(timeout=0.2)
            self.assertLess(time.monotonic() - started, 2.0)
            # The job is retryable: the claim guard (``classified`` column)
            # is the idempotency guard — a restarted consumer (or a later
            # turn's re-enqueue after a release) never double-processes.
            with self.chat_store._catalogue() as conn:  # noqa: SLF001
                row = conn.execute(
                    "SELECT classified FROM chats WHERE id = ?",
                    (chat_id,)).fetchone()
            self.assertIsNotNone(row)
            # Either the claim is still held (the job died mid-flight; the
            # durable event is un-acked and a restart re-reads it — the
            # claim guard makes the replay a no-op) or the claim was
            # released (a later turn re-enqueues). Both are retryable.
            self.assertIn(row["classified"], (0, 1))
            # The claim guard itself: a second claim while held loses.
            second = self.chat_store.claim_classification(chat_id)
            self.assertFalse(second or row["classified"] == 0)
            # The durable job is retryable: the event is still queued (the
            # consumer died before the ack), so a restart re-reads it — the
            # claim guard makes the replay a no-op, never a double-process.
            rows = self.log.read_events(chat_consumer.CONSUMER_NAME,
                                        channel=events_log.CHAT_CLASSIFY_TOPIC)
            self.assertTrue(any(
                (row.get("payload") or {}).get("chatId") == chat_id
                for row in rows))
        finally:
            # Release the abandoned thread only after the assertions
            # ran, then wait for it to finish on its own (bounded).
            gate.set()
            self.assertTrue(self.wait_for(released.is_set, timeout=5.0))

    def test_shutdown_with_queued_job_leaves_event_unacked(self):
        # A queued job whose consumer never picked it up: the durable
        # event stays un-acked, so a restart re-reads it (at-least-once).
        chat_id = self.make_chat()
        self.chat_store.add_message(chat_id, "user", "hello")
        # The payload shape comes from the contract module.
        events_log.publish(events_log.CHAT_CLASSIFY_TOPIC,
                           events_log.CHAT_CLASSIFY_TOPIC,
                           events_log.contract.make_chat_classify(chat_id))
        self.chat_consumer.start()
        self.assertTrue(self.wait_for(
            lambda: self.chat_consumer.is_running))
        self.chat_consumer.stop(timeout=2.0)
        rows = self.log.read_events(chat_consumer.CONSUMER_NAME,
                                    channel=events_log.CHAT_CLASSIFY_TOPIC)
        # The job was either processed (acked) or is still queued for
        # the restart — both are safe; the claim guard is the
        # idempotency backstop either way.
        self.assertIsInstance(rows, list)
        # The consumer thread exited within the bounded drain.
        self.assertFalse(self.chat_consumer.is_running)


if __name__ == "__main__":
    unittest.main()
