#!/usr/bin/env python3
"""Contract shape tests: every event kind, producer path -> decoder.

For every event kind that crosses the durable queue, this test
publishes a representative event through the *real producer path*
(:mod:`board_api._common`, :mod:`scheduler_publish`,
:mod:`coordinator.publishing`, :mod:`chat_classifier`) and asserts the
consumer-side decoder (:mod:`events_log.contract`) accepts it and reads
the expected fields. This is the enforcement layer that would have
caught the board-channel bug on day one: the producer published
``{"card": ...}`` with no ``type`` and the consumer looked for
``payload["type"]`` — a shape mismatch that is now impossible to
express silently.

The negative cases assert the decoder *rejects* malformed payloads
(missing ``type``, wrong shape) with :class:`ContractError`, and that
the coupled consumers turn a rejection into their documented outcome
(``ignored`` for the chat/pipeline consumers, retry/dead-letter for
the watch dispatcher).

Run with:  python -m unittest ralphman.tests.test_events_contract -v
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest

sys_path_hack = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, sys_path_hack)
sys.path.insert(0, os.path.join(sys_path_hack, "migrations"))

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


import events_log  # noqa: E402
from events_log import contract  # noqa: E402

# The dual-import pattern: the producers below prefer the
# package-qualified ``ralphman.events_log`` whenever the parent dir is
# importable, so the top-level ``events_log`` and the producers' module
# can be two distinct module objects with separate ``_default_log``
# globals. Alias the producers' objects so ``set_default_log`` below
# reaches every producer path under test (the same pattern
# ``test_coordinator_helpers`` documents).
import coordinator as coordinator_module  # noqa: E402
import chat_consumer as chat_consumer_module  # noqa: E402
import pipeline_consumer as pipeline_consumer_module  # noqa: E402
import watch_dispatcher._common as watch_common  # noqa: E402

from ralphman import migrations  # noqa: E402
from ralphman.migrations import board_migrations  # noqa: E402,F401
from ralphman import consumer_loop  # noqa: E402
from ralphman.consumer_loop import (  # noqa: E402
    HANDLED,
    IGNORED,
    FAILED,
    MAX_FAILURES,
)
import board_api._common as board_common  # noqa: E402
import scheduler_publish  # noqa: E402
import chat_classifier  # noqa: E402
import chat_consumer  # noqa: E402
import pipeline_consumer  # noqa: E402
from coordinator import publishing as coordinator_publishing  # noqa: E402
from watch_dispatcher import core as watch_core  # noqa: E402


CARD = {"id": "c1", "title": "a card", "status": "running"}
FEATURE = {"id": "f1", "title": "a feature", "status": "running"}


class _FakeStore:
    """A store stub: only the reads the producer paths make."""

    def __init__(self, card=None):
        self._card = card

    def get_card(self, card_id):
        return self._card

    def get_chat(self, chat_id):
        return {"id": chat_id, "title": "New Chat"}

    def is_classified(self, chat_id):
        return False

    def list_messages(self, chat_id):
        return [{"role": "user", "content": "hi"}]

    def claim_classification(self, chat_id):
        return True


class _FakeBoardStore:
    """The watch dispatcher's board store: records what was evaluated."""

    def __init__(self):
        self.evaluated_goals = []
        self.evaluated_features = []


class _FakeChatStore:
    pass


class ContractShapeTests(unittest.TestCase):
    """Every event kind: real producer path -> contract decoder."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-contract-test-")
        self.db_path = os.path.join(self.tmpdir, "board.db")
        conn = migrations.connect(self.db_path, journal_mode="OFF")
        try:
            board_migrations.BOARD_SCHEMA.migrate(conn)
        finally:
            conn.close()
        self.log = events_log.EventLog(self.db_path, journal_mode="OFF")
        # Route every producer module's default log at the temp log.
        for module in (events_log, coordinator_module.events_log,
                       chat_consumer_module.events_log,
                       pipeline_consumer_module.events_log,
                       watch_common.events_log):
            module.set_default_log(self.log)
            self.addCleanup(module.set_default_log, None)

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _rows(self, channel=None):
        return self.log.read_events("shape-tester", channel=channel)

    # -- board channel ------------------------------------------------------

    def test_scheduler_card_moved_round_trips(self):
        """``scheduler_publish.publish_card_moved`` -> decoder reads the
        card id from the full record."""
        scheduler_publish.publish_card_moved(_FakeStore(CARD), "c1")
        rows = self._rows(events_log.BOARD_CHANNEL)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["type"], "card_moved")
        self.assertEqual(contract.board_event_type(rows[0]), "card_moved")
        self.assertTrue(contract.is_card_event("card_moved"))
        self.assertEqual(contract.decode_board_card_id(rows[0]), "c1")

    def test_board_api_card_events_round_trip(self):
        """The board API's card lifecycle events (full record shape)."""
        for event_type in contract.CARD_RECORD_EVENTS:
            board_common._publish_board(event_type,
                                        contract.make_card_event(
                                            event_type, CARD))
        rows = self._rows(events_log.BOARD_CHANNEL)
        self.assertEqual(len(rows), 3)
        for row, event_type in zip(rows, contract.CARD_RECORD_EVENTS):
            self.assertEqual(contract.board_event_type(row), event_type)
            self.assertEqual(contract.decode_board_card_id(row), "c1")

    def test_board_api_card_id_events_round_trip(self):
        """The board API's id-only card events (``card_deleted`` ...)."""
        for event_type in contract.CARD_ID_EVENTS:
            board_common._publish_board(event_type,
                                        contract.make_card_id_event(
                                            event_type, "c1"))
        rows = self._rows(events_log.BOARD_CHANNEL)
        self.assertEqual(len(rows), 2)
        for row in rows:
            self.assertEqual(contract.decode_board_card_id(row), "c1")

    def test_board_api_feature_events_round_trip(self):
        """The board API's feature lifecycle events (both shapes)."""
        for event_type in contract.FEATURE_RECORD_EVENTS:
            board_common._publish_board(event_type,
                                        contract.make_feature_event(
                                            event_type, FEATURE))
        for event_type in contract.FEATURE_ID_EVENTS:
            board_common._publish_board(event_type,
                                        contract.make_feature_id_event(
                                            event_type, "f1"))
        rows = self._rows(events_log.BOARD_CHANNEL)
        self.assertEqual(len(rows), 5)
        for row in rows:
            self.assertTrue(contract.is_feature_event(
                contract.board_event_type(row)))
            self.assertEqual(contract.decode_board_feature_id(row), "f1")

    # -- transition topics ---------------------------------------------------

    def test_goal_transition_round_trips(self):
        board_common._publish_goal_transition("c1")
        rows = self._rows(events_log.GOAL_TRANSITION_TOPIC)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["type"], "goal.transition")
        self.assertEqual(contract.decode_transition(rows[0], "cardId"),
                         "c1")

    def test_feature_transition_round_trips(self):
        board_common._publish_feature_transition("f1")
        rows = self._rows(events_log.FEATURE_TRANSITION_TOPIC)
        self.assertEqual(len(rows), 1)
        self.assertEqual(contract.decode_transition(rows[0], "featureId"),
                         "f1")

    # -- pipeline topics -----------------------------------------------------

    def test_pipeline_run_finished_round_trips(self):
        """``_publish_pipeline`` fans out to the feature channel, the
        board mirror, and the ``pipeline.finished`` internal topic."""
        board_common._publish_pipeline("f1", "pipeline_run_finished",
                                       {"featureId": "f1", "ok": True})
        feature_rows = self._rows("feature-f1")
        self.assertEqual(len(feature_rows), 1)
        self.assertEqual(feature_rows[0]["type"], "pipeline_run_finished")
        board_rows = self._rows(events_log.BOARD_CHANNEL)
        self.assertEqual(len(board_rows), 1)
        self.assertEqual(board_rows[0]["payload"]["data"],
                         {"featureId": "f1", "ok": True})
        finished_rows = self._rows(events_log.PIPELINE_FINISHED_TOPIC)
        self.assertEqual(len(finished_rows), 1)
        self.assertEqual(
            contract.decode_transition(finished_rows[0], "featureId"),
            "f1")

    def test_pipeline_interrupted_round_trips(self):
        """The crash-recovery event rides the feature channel
        and the board mirror; both decode."""
        run = {"id": 7, "round": 2}
        coordinator_publishing.publish_interrupted("f1", run)
        feature_rows = self._rows("feature-f1")
        self.assertEqual(len(feature_rows), 1)
        payload = contract.decode_event(feature_rows[0])
        self.assertEqual(payload["featureId"], "f1")
        self.assertEqual(payload["runId"], 7)
        self.assertEqual(payload["round"], 2)
        board_rows = self._rows(events_log.BOARD_CHANNEL)
        self.assertEqual(len(board_rows), 1)
        self.assertEqual(board_rows[0]["payload"]["data"]["featureId"],
                         "f1")

    # -- handoff topics ------------------------------------------------------

    def test_feature_reviewable_round_trips(self):
        coordinator_publishing.publish_reviewable("f1", CARD)
        rows = self._rows(events_log.FEATURE_REVIEWABLE_TOPIC)
        self.assertEqual(len(rows), 1)
        self.assertEqual(contract.decode_feature_reviewable(rows[0]),
                         "f1")

    def test_chat_classify_round_trips(self):
        """The real producer path: ``maybe_classify_chat`` enqueues the
        job; the decoder reads the chat id."""
        enqueued = chat_classifier.maybe_classify_chat(_FakeStore(), "chat-1")
        self.assertTrue(enqueued)
        rows = self._rows(events_log.CHAT_CLASSIFY_TOPIC)
        self.assertEqual(len(rows), 1)
        self.assertEqual(contract.decode_chat_classify(rows[0]), "chat-1")


class DecoderRejectionTests(unittest.TestCase):
    """Negative cases: malformed payloads are rejected, not guessed at."""

    def _row(self, seq, channel, payload, event_type=None):
        return {"seq": seq, "channel": channel,
                "type": event_type, "payload": payload, "created": 1.0}

    def test_missing_type_stamp_is_rejected(self):
        """The historical bug shape: a payload with no ``type`` is a
        contract violation, not a silent no-op."""
        row = self._row(1, events_log.BOARD_CHANNEL, {"card": CARD})
        with self.assertRaises(contract.ContractError):
            contract.decode_event(row)

    def test_card_event_without_card_record_is_rejected(self):
        row = self._row(1, events_log.BOARD_CHANNEL,
                        {"type": "card_moved"}, "card_moved")
        with self.assertRaises(contract.ContractError):
            contract.decode_board_card_id(row)

    def test_feature_event_without_feature_record_is_rejected(self):
        row = self._row(1, events_log.BOARD_CHANNEL,
                        {"type": "feature_updated"}, "feature_updated")
        with self.assertRaises(contract.ContractError):
            contract.decode_board_feature_id(row)

    def test_transition_without_id_is_rejected(self):
        row = self._row(1, events_log.GOAL_TRANSITION_TOPIC,
                        {"type": "goal.transition"})
        with self.assertRaises(contract.ContractError):
            contract.decode_transition(row, "cardId")

    def test_non_dict_payload_is_rejected(self):
        row = self._row(1, events_log.BOARD_CHANNEL, "not-a-dict")
        with self.assertRaises(contract.ContractError):
            contract.decode_event(row)

    def test_rejection_is_logged_with_identifying_ids(self):
        """Logging discipline: the rejection log line names the row's
        identifying ids before the raise."""
        import logging
        row = self._row(9, events_log.CHAT_CLASSIFY_TOPIC,
                        {"type": "chat.classify"})
        with self.assertLogs("ralphman.events-contract",
                             level=logging.ERROR) as captured:
            with self.assertRaises(contract.ContractError):
                contract.decode_chat_classify(row)
        joined = "\n".join(captured.output)
        self.assertIn("seq=9", joined)
        self.assertIn("chatId=None", joined)


class ConsumerOutcomeTests(unittest.TestCase):
    """The coupled consumers' documented outcomes on contract rows."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-contract-consumer-")
        self.db_path = os.path.join(self.tmpdir, "board.db")
        conn = migrations.connect(self.db_path, journal_mode="OFF")
        try:
            board_migrations.BOARD_SCHEMA.migrate(conn)
        finally:
            conn.close()
        self.log = events_log.EventLog(self.db_path, journal_mode="OFF")
        for module in (events_log, coordinator_module.events_log,
                       chat_consumer_module.events_log,
                       pipeline_consumer_module.events_log,
                       watch_common.events_log):
            module.set_default_log(self.log)
            self.addCleanup(module.set_default_log, None)
        consumer_loop._failures.clear()
        self.addCleanup(consumer_loop._failures.clear)

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_chat_consumer_handles_a_contract_job(self):
        self.log.publish(events_log.CHAT_CLASSIFY_TOPIC,
                         events_log.CHAT_CLASSIFY_TOPIC,
                         contract.make_chat_classify("chat-1"))
        ran = []
        consumer = chat_consumer.ChatConsumer(
            store=_FakeStore(), event_log=self.log,
            classify_fn=lambda store, chat_id, settings:
                ran.append(chat_id) or True)
        self.assertEqual(consumer.consume_once(), 1)
        self.assertEqual(ran, ["chat-1"])

    def test_chat_consumer_ignores_a_malformed_job(self):
        """A row with no chatId is not this consumer's work: acked."""
        self.log.publish(events_log.CHAT_CLASSIFY_TOPIC,
                         events_log.CHAT_CLASSIFY_TOPIC,
                         {"nope": True})
        consumer = chat_consumer.ChatConsumer(
            store=_FakeStore(), event_log=self.log,
            classify_fn=lambda store, chat_id, settings: True)
        self.assertEqual(consumer.consume_once(), 1)
        self.assertEqual(self.log.dead_letters(), [])

    def test_pipeline_consumer_handles_a_contract_job(self):
        self.log.publish(events_log.FEATURE_REVIEWABLE_TOPIC,
                         events_log.FEATURE_REVIEWABLE_TOPIC,
                         contract.make_feature_reviewable("f1", "c1"))
        ran = []
        consumer = pipeline_consumer.PipelineConsumer(
            coordinator=None, event_log=self.log,
            run_fn=lambda feature_id: ran.append(feature_id))
        self.assertEqual(consumer.consume_once(), 1)
        self.assertEqual(ran, ["f1"])

    def test_pipeline_consumer_ignores_a_malformed_job(self):
        self.log.publish(events_log.FEATURE_REVIEWABLE_TOPIC,
                         events_log.FEATURE_REVIEWABLE_TOPIC,
                         {"nope": True})
        consumer = pipeline_consumer.PipelineConsumer(
            coordinator=None, event_log=self.log,
            run_fn=lambda feature_id: None)
        self.assertEqual(consumer.consume_once(), 1)
        self.assertEqual(self.log.dead_letters(), [])

    def test_watch_dispatcher_handles_board_and_transition_rows(self):
        """The dispatcher decodes every coupled producer's row shape."""
        dispatcher = watch_core.WatchDispatcher(
            board_store=_FakeBoardStore(), chat_store=_FakeChatStore(),
            event_log=self.log)
        dispatcher.evaluate_goal = lambda card_id: \
            dispatcher.store.evaluated_goals.append(card_id)
        dispatcher.evaluate_feature = lambda feature_id: \
            dispatcher.store.evaluated_features.append(feature_id)
        # The real producer paths, straight into the temp log.
        scheduler_publish.publish_card_moved(_FakeStore(CARD), "c1")
        board_common._publish_goal_transition("c1")
        board_common._publish_feature_transition("f1")
        board_common._publish_pipeline("f1", "pipeline_run_finished",
                                       {"featureId": "f1"})
        acked = dispatcher.consume_once()
        # 7 rows: card_moved + goal.transition + feature.transition +
        # the pipeline fan-out (feature channel, board mirror,
        # pipeline.finished topic).
        self.assertEqual(acked, 7)
        # card_moved (board) + goal.transition (hook) + the
        # pipeline.finished topic (the card's feature is the same id).
        self.assertEqual(dispatcher.store.evaluated_goals,
                         ["c1", "c1", "c1"])
        # The feature channel and the board mirror are IGNORED by the
        # dispatcher (not its taxonomy); only the feature.transition
        # and pipeline.finished topics evaluate.
        self.assertEqual(dispatcher.store.evaluated_features,
                         ["f1", "f1"])

    def test_watch_dispatcher_dead_letters_a_malformed_board_row(self):
        """A board row whose type is a card event but carries no record
        is a contract violation: the retry loop retries it, then
        dead-letters it past the bound (loud, not silent)."""
        self.log.publish(events_log.BOARD_CHANNEL, "card_moved",
                         {"type": "card_moved"})
        dispatcher = watch_core.WatchDispatcher(
            board_store=_FakeBoardStore(), chat_store=_FakeChatStore(),
            event_log=self.log)
        name = watch_core.CONSUMER_NAME
        for _ in range(MAX_FAILURES - 1):
            self.assertEqual(dispatcher.consume_once(), 0)
        self.assertEqual(dispatcher.consume_once(), 1)
        parked = self.log.dead_letters(name)
        self.assertEqual(len(parked), 1)
        self.assertEqual(parked[0]["seq"], 1)


if __name__ == "__main__":
    unittest.main()