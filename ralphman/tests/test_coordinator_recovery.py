#!/usr/bin/env python3
"""Recovery, lifecycle, handoff, and event-publish tests for the
feature coordinator (ralphman/coordinator.py): stale-reviewing
recovery (goal 33), the stopped/started coordinator gate, the
scheduler-to-coordinator handoff via the durable queue (goal 32), and
the sink's on_event publishing on the feature/board channels (goal 16).

Split out of the former ``test_coordinator.py`` (goal: split by area).
Shared fixtures live in ``coordinator_helpers.py``.

Run with:  python -m unittest ralphman.tests.test_coordinator_recovery -v
"""

import os
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from coordinator_helpers import (  # noqa: E402
    CoordinatorTestBase,
    FakeAgentRunner,
    FakeResult,
    PIPELINE_INTERRUPTED_EVENT,
    RECOVERY_ERROR,
    events_log,
)


class RecoveryTest(CoordinatorTestBase):
    def test_stale_reviewing_feature_is_recovered(self):
        feature = self.make_feature(status="reviewing")
        run_id = self.store.create_pipeline_run(feature["id"], 1)
        recovered = self.coordinator.recover()
        self.assertEqual(recovered, [feature["id"]])
        run = self.store.get_pipeline_run(run_id)
        self.assertEqual(run["status"], "failed")
        self.assertEqual(run["outcome"], RECOVERY_ERROR)
        feature_row = self.store.get_feature(feature["id"])
        self.assertEqual(feature_row["needs_attention"], 1)
        self.assertIn(RECOVERY_ERROR, feature_row["description"])
        # No auto re-run: the feature stays reviewing, no new run.
        self.assertEqual(feature_row["status"], "reviewing")
        self.assertEqual(len(self.store.list_pipeline_runs(feature["id"])), 1)

    def test_recovery_ignores_other_statuses(self):
        running = self.make_feature(title="running", status="running")
        self.store.create_pipeline_run(running["id"], 1)
        self.assertEqual(self.coordinator.recover(), [])
        self.assertEqual(
            self.store.get_pipeline_run(
                self.store.list_pipeline_runs(running["id"])[0]["id"]
            )["status"], "running")

    def test_recovery_publishes_pipeline_interrupted_event(self):
        # Goal 33 (Option A): the interrupted run is failed + flagged
        # attention (the existing semantics) AND a durable
        # ``pipeline.interrupted`` event is published so the UI/agent
        # can see what happened and a re-run is one action away.
        feature = self.make_feature(status="reviewing")
        run_id = self.store.create_pipeline_run(feature["id"], 1)
        self.coordinator.recover()
        rows = self.log.read_events(
            "recovery-test", channel="feature-%s" % feature["id"])
        interrupted = [r for r in rows
                       if r["payload"].get("type") == PIPELINE_INTERRUPTED_EVENT]
        self.assertEqual(len(interrupted), 1)
        payload = interrupted[0]["payload"]
        self.assertEqual(payload["featureId"], feature["id"])
        self.assertEqual(payload["runId"], run_id)
        self.assertEqual(payload["round"], 1)
        self.assertEqual(payload["outcome"], RECOVERY_ERROR)
        # The board channel also carries the event (the
        # ``{type, data}`` convention), so the board view reconciles.
        board_rows = self.log.read_events(
            "recovery-test", channel="board")
        self.assertTrue(any(
            r["payload"].get("type") == PIPELINE_INTERRUPTED_EVENT
            for r in board_rows))

    def test_recovery_resets_lagging_consumer_cursors(self):
        # Goal 33 cursor hygiene: a cursor behind the pruned window is
        # reset per the documented rule during recovery, so a restart
        # never strands a consumer.
        self.log.publish("board", "card_created", {"cardId": "c1"})
        self.log.publish("board", "card_updated", {"cardId": "c1"})
        self.log.ack("lagging-consumer", 1)
        # Prune with a row-count cap: rows 1-2 fall out of the window
        # and the cursor now points at deleted rows.
        capped = events_log.EventLog(self.board_path, max_rows=1)
        self.assertEqual(capped.prune(), 1)
        self.coordinator.recover()
        # The stored cursor was reset to the oldest surviving row minus
        # one (the documented rule): the consumer re-reads from the
        # oldest surviving row.
        self.assertEqual(self.log.get_cursor("lagging-consumer"), 1)
        rows = self.log.read_events("lagging-consumer")
        self.assertEqual([r["seq"] for r in rows], [2])


class StoppedCoordinatorTest(CoordinatorTestBase):
    def test_stopped_coordinator_does_not_run_pipelines(self):
        feature = self.make_feature()
        card = self.make_card(feature["id"], column="wip")
        # Not started: on_card_done still moves the feature to
        # reviewing (the rollup transition), but run_pipeline is gated
        # on is_running, so no pipeline run happens.
        self.coordinator.on_card_done(
            self.store.move_card(card["id"], "done", reason="scheduler"))
        self.assertEqual(self.store.get_feature(feature["id"])["status"],
                         "reviewing")
        self.assertEqual(self.store.list_pipeline_runs(feature["id"]), [])
        self.assertIsNone(self.coordinator.run_pipeline(feature["id"]))

    def test_started_coordinator_resumes(self):
        feature = self.make_feature()
        card = self.make_card(feature["id"], column="wip")
        self.coordinator.on_card_done(
            self.store.move_card(card["id"], "done", reason="scheduler"))
        self.assertEqual(self.store.list_pipeline_runs(feature["id"]), [])
        self.start_coordinator()
        # A second rollup (the feature is reviewing again) runs the
        # pipeline now that the coordinator is running.
        self.coordinator.run_pipeline(feature["id"])
        runs = self.store.list_pipeline_runs(feature["id"])
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]["outcome"], "clean")


class HandoffTest(CoordinatorTestBase):
    """Goal 32: the scheduler-to-coordinator handoff via the queue."""

    def test_rollup_publishes_reviewable_and_consumer_runs_pipeline(self):
        # The rollup hook publishes ``feature.reviewable`` and returns
        # immediately; the pipeline runs on the consumer thread, not
        # the caller's (scheduler) thread.
        feature = self.make_feature()
        card = self.make_card(feature["id"], column="wip")
        self.start_coordinator()  # coordinator only — no consumer yet
        caller_thread = threading.current_thread()
        run_threads = []
        original_run = self.coordinator.run_pipeline

        def spy_run(feature_id):
            run_threads.append(threading.current_thread())
            return original_run(feature_id)

        self.coordinator.run_pipeline = spy_run
        self.coordinator.on_card_done(
            self.store.move_card(card["id"], "done", reason="scheduler"))
        # The hook returned synchronously: the feature is reviewing,
        # the event is on the durable queue, and no run has started.
        self.assertEqual(self.store.get_feature(feature["id"])["status"],
                         "reviewing")
        rows = self.log.read_events("peek", after_seq=0,
                                    channel=events_log.FEATURE_REVIEWABLE_TOPIC)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["payload"]["featureId"], feature["id"])
        self.assertEqual(rows[0]["payload"]["cardId"], card["id"])
        self.assertEqual(run_threads, [])
        # Starting the consumer runs the pipeline — on the consumer
        # thread, never on the caller's (scheduler) thread.
        self.start_consumer()
        self.assertTrue(self.wait_for(
            lambda: self.store.get_feature(feature["id"])["status"]
            == "complete"))
        self.assertEqual(len(run_threads), 1)
        self.assertIsNot(run_threads[0], caller_thread)
        self.assertEqual(run_threads[0].name, "ralphman-pipeline-consumer")
        # The event was acked: the consumer's cursor advanced past it
        # (a read from the consumer's own cursor returns nothing).
        self.assertTrue(self.wait_for(
            lambda: self.log.read_events(
                "pipeline-consumer",
                channel=events_log.FEATURE_REVIEWABLE_TOPIC) == []))

    def test_two_rollups_for_same_feature_never_run_concurrently(self):
        # Ordering decision (goal 32): queue, no coalescing. Two
        # ``feature.reviewable`` events for the same feature are
        # processed strictly one at a time — the consumer thread's
        # sequential loop is the primary ordering, ``_pipeline_lock``
        # the backstop. Either way, two concurrent runs are impossible.
        feature = self.make_feature()
        card = self.make_card(feature["id"], column="wip")
        self.start_coordinator()
        active = []
        max_active = []
        state_lock = threading.Lock()
        original_run = self.coordinator.run_pipeline

        def slow_run(feature_id):
            with state_lock:
                active.append(feature_id)
                max_active.append(len(active))
            time.sleep(0.15)
            result = original_run(feature_id)
            with state_lock:
                active.remove(feature_id)
            return result

        self.coordinator.run_pipeline = slow_run
        self.coordinator.on_card_done(
            self.store.move_card(card["id"], "done", reason="scheduler"))
        # A second rollup for the same feature: the feature is
        # ``reviewing`` now, so the hook itself is a no-op — publish a
        # second event directly to exercise the consumer's ordering.
        events_log.publish(
            events_log.FEATURE_REVIEWABLE_TOPIC,
            events_log.FEATURE_REVIEWABLE_TOPIC,
            {"type": events_log.FEATURE_REVIEWABLE_TOPIC,
             "featureId": feature["id"], "cardId": card["id"]})
        self.start_consumer()
        self.assertTrue(self.wait_for(
            lambda: self.store.get_feature(feature["id"])["status"]
            == "complete"))
        # Both events were consumed (the second is a no-op run: the
        # feature is no longer reviewing), but never concurrently —
        # the max concurrent count never exceeded one.
        self.assertTrue(self.wait_for(
            lambda: len(max_active) == 2))
        self.assertTrue(all(count == 1 for count in max_active))
        self.assertEqual(len(self.store.list_pipeline_runs(feature["id"])), 1)


class PipelineEventPublishTest(CoordinatorTestBase):
    """The sink's on_event hook publishes raw rows on the feature channel.

    Goal 16: the board UI appends live transcript events from the
    ``feature-<id>`` SSE channel, so every ``pipeline_events`` row the
    sink writes must also be published as a ``pipeline_event`` (and
    mirrored on the board channel wrapped as ``{type, data}``).
    """

    def _drain(self, q):
        events = []
        while True:
            try:
                events.append(q.get_nowait())
            except Exception:
                return events

    def test_sink_events_publish_on_feature_and_board_channels(self):
        import events as event_bus_module
        feature = self.make_feature()
        card = self.make_card(feature["id"], column="wip")
        feature_channel = "feature-" + feature["id"]
        feature_q = event_bus_module.bus.subscribe(feature_channel)
        board_q = event_bus_module.bus.subscribe("board")

        def responder(index, call):
            call["sink"].emit(1, "model_message", 0,
                              {"text": "hello from step %d" % index},
                              time.time())
            return None

        self.coordinator._agent_runner = FakeAgentRunner(responder)
        self.start_handoff()
        self.coordinator.on_card_done(
            self.store.move_card(card["id"], "done", reason="scheduler"))
        self.assertTrue(self.wait_for(
            lambda: self.store.get_feature(feature["id"])["status"]
            == "complete"))

        feature_events = self._drain(feature_q)
        board_events = self._drain(board_q)
        try:
            event_bus_module.bus.unsubscribe(feature_channel, feature_q)
            event_bus_module.bus.unsubscribe("board", board_q)
        except Exception:
            pass

        rows = [e for e in feature_events if e["type"] == "pipeline_event"]
        self.assertTrue(rows, "no pipeline_event publishes on the feature "
                              "channel: %r" % (feature_events,))
        # One row per emitted event: the lint step, the docs step, and
        # the consolidation step each emit exactly one.
        self.assertEqual(len(rows), 3)
        payloads = [e["payload"] for e in rows]
        self.assertEqual([p["kind"] for p in payloads],
                         ["model_message"] * 3)
        self.assertEqual([p["iteration"] for p in payloads], [1, 1, 1])
        self.assertEqual([p["payload"]["text"] for p in payloads],
                         ["hello from step 0", "hello from step 1",
                          "hello from step 2"])
        # The seq values are the real pipeline_events row ids, in order.
        seqs = [p["seq"] for p in payloads]
        self.assertEqual(seqs, sorted(seqs))
        self.assertEqual(len(set(seqs)), 3)
        # The camelCase shape the board UI reads.
        for p in payloads:
            self.assertEqual(p["featureId"], feature["id"])
            self.assertIn("runId", p)
            self.assertIn("stepId", p)
            self.assertIn("created", p)
        # The rows match what the sink actually wrote to board.db.
        run_id = self.store.list_pipeline_runs(feature["id"])[0]["id"]
        stored = self.coordinator._agent_runner.calls[0]["sink"].events()
        self.assertEqual([p["seq"] for p in payloads],
                         [row["seq"] for row in stored])
        # The board channel mirrors each row wrapped as {type, data}.
        mirrors = [e["payload"] for e in board_events
                   if e["type"] == "pipeline_event"]
        self.assertEqual(len(mirrors), 3)
        for mirror in mirrors:
            self.assertEqual(mirror["type"], "pipeline_event")
            self.assertEqual(mirror["data"]["featureId"], feature["id"])

    def test_publish_failure_does_not_break_the_run(self):
        import events as event_bus_module
        feature = self.make_feature()
        card = self.make_card(feature["id"], column="wip")
        feature_channel = "feature-" + feature["id"]

        def responder(index, call):
            call["sink"].emit(1, "model_message", 0, {"text": "x"},
                              time.time())
            return None

        self.coordinator._agent_runner = FakeAgentRunner(responder)
        self.start_handoff()
        # Break the publish path: the sink's callback must swallow the
        # failure so the pipeline run completes anyway.
        original = self.coordinator._publish_event_row

        def boom(*args, **kwargs):
            raise RuntimeError("bus is down")

        self.coordinator._publish_event_row = boom
        try:
            self.coordinator.on_card_done(
                self.store.move_card(card["id"], "done",
                                     reason="scheduler"))
            self.assertTrue(self.wait_for(
                lambda: self.store.get_feature(feature["id"])["status"]
                == "complete"))
        finally:
            self.coordinator._publish_event_row = original
        self.assertEqual(self.store.get_feature(feature["id"])["status"],
                         "complete")
        # The events still landed in board.db.
        run_id = self.store.list_pipeline_runs(feature["id"])[0]["id"]
        steps = self.store.list_pipeline_steps(run_id)
        self.assertTrue(steps)
        # Every step's sink wrote its event to board.db. (All sinks
        # share one run, so ``events()`` returns every row of the run;
        # one row per step, all model_message.)
        for call in self.coordinator._agent_runner.calls:
            rows = call["sink"].events()
            self.assertEqual(len(rows), len(self.coordinator._agent_runner.calls))
            self.assertTrue(all(row["kind"] == "model_message"
                                for row in rows))


if __name__ == "__main__":
    unittest.main()
