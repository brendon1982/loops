#!/usr/bin/env python3
"""Tests for the chat auto-classifier and its queued job.

Covers the trigger point (``chat_api.send_chat_message``'s worker calls
``chat_classifier.maybe_classify_chat`` after a successful turn, which
publishes a ``chat.classify`` job on the durable queue), the
once-per-chat guard (the ``classified`` DB column plus the
default-title check), the rename path (the shared helper: store
rename + ``chat_updated`` SSE event), the consumer's bounded retry,
the claim guard's idempotency (two consumers / a replayed
job never double-classify) and the failure behaviour (title unchanged,
claim released so a later turn can re-enqueue).

The classifier's model call is faked through ``chat_classifier``'s
``_test_chat_fn`` seam; the turn itself is faked by replacing
``chat_api.chat_engine.run_chat_turn`` (the same seam
``test_chat_endpoints.py`` uses). The durable queue is pointed at a
throwaway board database via ``events_log.set_default_log``.

Run with:  python -m unittest ralphman.tests.chat_engine.test_chat_classifier -v
"""

import logging
import os
import shutil
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "..", ".."))

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "..", "migrations"))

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


import chat_api  # noqa: E402
from chat_support import chat_classifier  # noqa: E402
from consumers import chat as chat_consumer  # noqa: E402
import events as event_bus_module  # noqa: E402
import events_log  # noqa: E402
import paths  # noqa: E402

# ``consumers.chat`` imports the package-qualified
# ``ralphman.chat_support.chat_classifier``
# and ``ralphman.events_log`` (its try-branch succeeds whenever the
# parent dir is importable), so the top-level modules and the consumer's
# can be two distinct module objects with separate globals (the same
# dual-import pattern ``test_coordinator.py`` documents). Alias the
# consumer's objects so the ``_test_chat_fn`` seam and
# ``set_default_log`` below reach the consumer's calls.
chat_classifier = chat_consumer.chat_classifier  # noqa: E402
events_log = chat_consumer.events_log  # noqa: E402

# Canonical snapshot list: every mutable ``paths`` attribute (see
# ``paths_snapshot.py``).
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from paths_snapshot import PATH_ATTRS as _PATH_ATTRS  # noqa: E402
from db_template import PathsTemplateMixin  # noqa: E402


def _wait_until(predicate, timeout=5.0, interval=0.01):
    """Poll ``predicate`` until True or the timeout expires."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return predicate()


class ChatClassifierTest(PathsTemplateMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.tmpdir = tempfile.mkdtemp()
        self._orig = {name: getattr(paths, name) for name in _PATH_ATTRS}
        self._orig_turn = chat_api.chat_engine.run_chat_turn
        # ``journal_mode="OFF"`` is the test-only seam (see
        # ``tools/support/sqlite_conn.py``): throwaway databases skip the WAL
        # close-time checkpoint. The shared harness
        # (db_template.PathsTemplateMixin) builds one pre-migrated
        # board template per class; ``configure_paths()`` runs
        # ``paths.configure()`` with the same seam and swaps in a
        # store opened over a copy of the template.
        self.configure_paths(paths, root=self.tmpdir,
                             data_dir=os.path.join(self.tmpdir, "data"))
        # The durable queue points at this test's board db. The
        # template-backed store already carries the ``events_log``
        # table (the turn worker's publish goes through the default
        # log, which must find the schema).
        self.log = events_log.EventLog(
            os.path.join(self.tmpdir, "data", "board.db"),
            journal_mode="OFF")
        events_log.set_default_log(self.log)
        # Test seam: the classifier's model call. Tests replace it with a
        # fake; the default would hit the network.
        self._orig_classify_fn = chat_classifier._test_chat_fn
        chat_classifier._test_chat_fn = None

    def tearDown(self):
        # Capture the store built by ``configure_paths()`` BEFORE the
        # snapshot restore below overwrites the ``paths`` attributes:
        # the restore swaps the temp store out, and a store that is
        # never closed leaks its flush timer for the process lifetime.
        store = paths.chat_store
        chat_api.chat_engine.run_chat_turn = self._orig_turn
        chat_classifier._test_chat_fn = self._orig_classify_fn
        events_log.set_default_log(None)
        chat_api.turn_manager_module.manager._turns.clear()
        for name, value in self._orig.items():
            setattr(paths, name, value)
        if store is not None:
            store.close()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    # -- helpers -----------------------------------------------------------

    def _fake_turn(self, reply="fake reply"):
        """Replace run_chat_turn with a fake that stores a canned reply."""
        def fake_turn(*, store, chat_id, user_text, **kwargs):
            store.add_message(chat_id, "user", user_text)
            store.add_message(chat_id, "assistant", reply)
            return {"reply": reply}
        chat_api.chat_engine.run_chat_turn = fake_turn

    def _wait_turn(self, chat_id, timeout=5.0):
        """Wait until the turn worker thread has fully finished.

        ``is_running`` flips to False the moment ``run()`` sets
        ``turn.state = "completed"`` — which happens *before* the
        worker's post-turn classification dispatch (the durable
        publish). Waiting on the worker thread instead guarantees the
        publish has landed before the test reads the queue.
        """
        manager = chat_api.turn_manager_module.manager
        turn = manager.get_turn(chat_id)
        thread = turn.thread if turn is not None else None
        if thread is not None:
            thread.join(timeout)
            return not thread.is_alive()
        return _wait_until(
            lambda: not manager.is_running(chat_id), timeout=timeout)

    def _send(self, chat_id, text="hello there"):
        return chat_api.send_chat_message(chat_id, text)

    def _make_consumer(self, classify_fn=None, store=None):
        """A ChatConsumer wired to this test's store and durable log."""
        return chat_consumer.ChatConsumer(
            store or paths.get_chat_store(), event_log=self.log,
            settings_fn=lambda: {}, classify_fn=classify_fn,
            poll_interval=0.02)

    # -- tests -------------------------------------------------------------

    def test_first_turn_enqueues_job_and_consumer_classifies(self):
        """Queue test: the turn enqueues; the consumer classifies."""
        store = paths.get_chat_store()
        chat = store.create_chat()
        chat_id = chat["id"]
        self._fake_turn()
        calls = []

        def fake_chat(base_url, api_key, model, messages, tools, **kwargs):
            calls.append({"messages": messages, "tools": tools})
            return {"content": "Fix the login bug"}

        chat_classifier._test_chat_fn = fake_chat
        # Subscribe BEFORE the turn so the rename event cannot be missed.
        q = event_bus_module.bus.subscribe(chat_id)

        def _renamed_event():
            """Drain the queue; True once the chat_updated event is seen."""
            try:
                while True:
                    event = q.get_nowait()
                    if (event["type"] == "chat_updated"
                            and event["payload"]["title"] == "Fix the login bug"):
                        return True
            except Exception:  # queue.Empty
                return False

        try:
            self._send(chat_id)
            self.assertTrue(self._wait_turn(chat_id))
            # The turn enqueued a durable job (no thread was spawned).
            rows = self.log.read_events("probe",
                                        channel=events_log.CHAT_CLASSIFY_TOPIC)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["payload"]["chatId"], chat_id)
            # The consumer performs the classification.
            consumer = self._make_consumer()
            self.assertEqual(consumer.consume_once(), 1)
            # The rename went through the shared helper: title + event.
            self.assertEqual(store.get_chat(chat_id)["title"],
                             "Fix the login bug")
            self.assertTrue(_renamed_event())
            # The job was acked: the cursor advanced past it.
            self.assertEqual(consumer.consume_once(), 0)
        finally:
            event_bus_module.bus.unsubscribe(chat_id, q)
        # Exactly one model call, with no tools.
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["tools"], [])
        # The classified flag is set (survives restarts).
        self.assertTrue(store.is_classified(chat_id))

    def test_second_turn_does_not_reclassify(self):
        store = paths.get_chat_store()
        chat = store.create_chat()
        chat_id = chat["id"]
        self._fake_turn()
        calls = []

        def fake_chat(base_url, api_key, model, messages, tools, **kwargs):
            calls.append(messages)
            return {"content": "First Title"}

        chat_classifier._test_chat_fn = fake_chat
        self._send(chat_id)
        self.assertTrue(self._wait_turn(chat_id))
        consumer = self._make_consumer()
        self.assertEqual(consumer.consume_once(), 1)
        self.assertEqual(store.get_chat(chat_id)["title"], "First Title")
        self.assertEqual(len(calls), 1)
        # A second turn must not enqueue another job (cheap guard).
        self._send(chat_id, "another question")
        self.assertTrue(self._wait_turn(chat_id))
        self.assertEqual(consumer.consume_once(), 0)
        self.assertEqual(len(calls), 1)
        self.assertEqual(store.get_chat(chat_id)["title"], "First Title")

    def test_failing_classification_retries_then_releases_claim(self):
        """Retry test: bounded attempts, then give up cleanly."""
        store = paths.get_chat_store()
        chat = store.create_chat()
        chat_id = chat["id"]
        original_title = chat["title"]
        self._fake_turn()
        calls = []

        def failing_chat(base_url, api_key, model, messages, tools, **kwargs):
            calls.append(messages)
            raise RuntimeError("model exploded")

        chat_classifier._test_chat_fn = failing_chat
        self._send(chat_id)
        self.assertTrue(self._wait_turn(chat_id))
        consumer = self._make_consumer()
        self.assertEqual(consumer.consume_once(), 1)
        # Bounded retries: exactly MAX_ATTEMPTS attempts, then give up.
        self.assertEqual(len(calls), chat_consumer.MAX_ATTEMPTS)
        # The turn is unaffected and the title is unchanged.
        turn = chat_api.turn_manager_module.manager.get_turn(chat_id)
        self.assertEqual(turn.state, "completed")
        self.assertEqual(store.get_chat(chat_id)["title"], original_title)
        # The claim was released so a later turn can re-enqueue.
        self.assertFalse(store.is_classified(chat_id))
        # The job was acked anyway (a poisoned job must not wedge the
        # consumer): no further events.
        self.assertEqual(consumer.consume_once(), 0)
        # A later turn with a working model renames the chat.
        def working_chat(base_url, api_key, model, messages, tools, **kwargs):
            calls.append(messages)
            return {"content": "Retry Title"}

        chat_classifier._test_chat_fn = working_chat
        self._send(chat_id, "second try")
        self.assertTrue(self._wait_turn(chat_id))
        self.assertEqual(consumer.consume_once(), 1)
        self.assertEqual(store.get_chat(chat_id)["title"], "Retry Title")
        self.assertEqual(len(calls), chat_consumer.MAX_ATTEMPTS + 1)

    def test_two_consumers_do_not_double_classify(self):
        """Idempotency test: the claim guard wins the race."""
        store = paths.get_chat_store()
        chat = store.create_chat()
        chat_id = chat["id"]
        store.add_message(chat_id, "user", "hello")
        store.add_message(chat_id, "assistant", "hi")
        calls = []

        def fake_chat(base_url, api_key, model, messages, tools, **kwargs):
            calls.append(messages)
            return {"content": "Once Only"}

        chat_classifier._test_chat_fn = fake_chat
        # The payload shape comes from the contract module.
        events_log.publish(events_log.CHAT_CLASSIFY_TOPIC,
                           events_log.CHAT_CLASSIFY_TOPIC,
                           events_log.contract.make_chat_classify(chat_id))
        # Two consumers, each with its own cursor, both read the job.
        first = self._make_consumer()
        second = self._make_consumer()
        first_rows = self.log.read_events(
            chat_consumer.CONSUMER_NAME,
            channel=events_log.CHAT_CLASSIFY_TOPIC)
        second_rows = self.log.read_events(
            "chat-consumer-2", channel=events_log.CHAT_CLASSIFY_TOPIC)
        self.assertEqual(len(first_rows), 1)
        self.assertEqual(len(second_rows), 1)
        # The first consumer claims and classifies; the second loses the
        # claim and skips (no second model call).
        first._handle_event(first_rows[0])
        second._handle_event(second_rows[0])
        self.assertEqual(len(calls), 1)
        self.assertEqual(store.get_chat(chat_id)["title"], "Once Only")
        self.assertTrue(store.is_classified(chat_id))

    def test_replayed_job_after_restart_does_not_double_classify(self):
        """Idempotency test: a crash-before-ack replay is a no-op."""
        store = paths.get_chat_store()
        chat = store.create_chat()
        chat_id = chat["id"]
        store.add_message(chat_id, "user", "hello")
        store.add_message(chat_id, "assistant", "hi")
        calls = []

        def fake_chat(base_url, api_key, model, messages, tools, **kwargs):
            calls.append(messages)
            return {"content": "Once Only"}

        chat_classifier._test_chat_fn = fake_chat
        # The payload shape comes from the contract module.
        events_log.publish(events_log.CHAT_CLASSIFY_TOPIC,
                           events_log.CHAT_CLASSIFY_TOPIC,
                           events_log.contract.make_chat_classify(chat_id))
        consumer = self._make_consumer()
        # The job runs but the ack never lands (crash before ack): the
        # cursor stays behind, so the event is re-read after restart.
        rows = self.log.read_events(
            chat_consumer.CONSUMER_NAME,
            channel=events_log.CHAT_CLASSIFY_TOPIC)
        consumer._handle_event(rows[0])
        self.assertEqual(len(calls), 1)
        # "Restart": a fresh consumer re-reads the same event.
        restarted = self._make_consumer()
        self.assertEqual(restarted.consume_once(), 1)
        # The claim guard makes the replay a no-op: no second call.
        self.assertEqual(len(calls), 1)
        self.assertEqual(store.get_chat(chat_id)["title"], "Once Only")

    def test_classification_failure_never_touches_the_turn(self):
        """Isolation test: the completed turn is untouched."""
        store = paths.get_chat_store()
        chat = store.create_chat()
        chat_id = chat["id"]
        self._fake_turn(reply="the real reply")

        def failing_chat(base_url, api_key, model, messages, tools, **kwargs):
            raise RuntimeError("model exploded")

        chat_classifier._test_chat_fn = failing_chat
        self._send(chat_id)
        self.assertTrue(self._wait_turn(chat_id))
        # The turn completed with its messages intact.
        turn = chat_api.turn_manager_module.manager.get_turn(chat_id)
        self.assertEqual(turn.state, "completed")
        self.assertIsNone(turn.error)
        stored = store.list_messages(chat_id)
        self.assertEqual([m["role"] for m in stored], ["user", "assistant"])
        self.assertEqual(stored[-1]["content"], "the real reply")
        # The consumer's failing job (with its bounded retries) leaves
        # every bit of the turn's state alone.
        consumer = self._make_consumer()
        self.assertEqual(consumer.consume_once(), 1)
        turn = chat_api.turn_manager_module.manager.get_turn(chat_id)
        self.assertEqual(turn.state, "completed")
        self.assertIsNone(turn.error)
        stored = store.list_messages(chat_id)
        self.assertEqual([m["role"] for m in stored], ["user", "assistant"])
        self.assertEqual(stored[-1]["content"], "the real reply")

    def test_manually_renamed_chat_is_not_classified(self):
        store = paths.get_chat_store()
        chat = store.create_chat("My Own Title")
        chat_id = chat["id"]
        self._fake_turn()
        calls = []

        def fake_chat(base_url, api_key, model, messages, tools, **kwargs):
            calls.append(messages)
            return {"content": "Should Not Happen"}

        chat_classifier._test_chat_fn = fake_chat
        self._send(chat_id)
        self.assertTrue(self._wait_turn(chat_id))
        # The cheap guard never enqueues a manually renamed chat.
        self.assertEqual(
            self.log.read_events("probe",
                                 channel=events_log.CHAT_CLASSIFY_TOPIC), [])
        consumer = self._make_consumer()
        self.assertEqual(consumer.consume_once(), 0)
        self.assertEqual(calls, [])
        self.assertEqual(store.get_chat(chat_id)["title"], "My Own Title")
        self.assertFalse(store.is_classified(chat_id))

    def test_empty_chat_is_not_classified(self):
        store = paths.get_chat_store()
        chat = store.create_chat()
        chat_id = chat["id"]
        calls = []

        def fake_chat(base_url, api_key, model, messages, tools, **kwargs):
            calls.append(messages)
            return {"content": "Nope"}

        chat_classifier._test_chat_fn = fake_chat
        # Direct dispatch on a chat with zero messages: no job enqueued.
        self.assertFalse(
            chat_classifier.maybe_classify_chat(store, chat_id))
        self.assertEqual(
            self.log.read_events("probe",
                                 channel=events_log.CHAT_CLASSIFY_TOPIC), [])
        self.assertEqual(calls, [])

    def test_classified_flag_survives_store_reopen(self):
        store = paths.get_chat_store()
        chat = store.create_chat()
        chat_id = chat["id"]
        store.mark_classified(chat_id)
        self.assertTrue(store.is_classified(chat_id))
        # Reopen the catalogue: the flag is a DB column, not memory.
        from chats import ChatStore
        store.close()
        paths.chat_store = None
        reopened = ChatStore(paths.CHAT_DB_FILE,
                             journal_mode="OFF")
        try:
            self.assertTrue(reopened.is_classified(chat_id))
            # And the claim is not granted twice.
            self.assertFalse(reopened.claim_classification(chat_id))
        finally:
            reopened.close()

    def test_clean_title_normalises_model_output(self):
        self.assertEqual(chat_classifier.clean_title('  "Fix the bug"  '),
                         "Fix the bug")
        self.assertEqual(chat_classifier.clean_title("A title.\n"), "A title")
        self.assertEqual(chat_classifier.clean_title("   "), "")
        self.assertEqual(chat_classifier.clean_title(""), "")
        self.assertEqual(len(chat_classifier.clean_title("x" * 200)), 80)

    def test_is_default_title(self):
        self.assertTrue(chat_classifier.is_default_title("New Chat"))
        self.assertTrue(chat_classifier.is_default_title("Chat 3"))
        self.assertTrue(chat_classifier.is_default_title(""))
        self.assertFalse(chat_classifier.is_default_title("Real Title"))

    def test_vanished_chat_logs_debug_and_returns_false(self):
        """The vanished-chat swallow logs at debug and returns
        False — the control flow is unchanged, only a record is added."""
        store = paths.get_chat_store()
        records = []

        class _Collector(logging.Handler):
            def emit(self, record):
                records.append(record)

        # Note the hyphen in the logger name ("ralphman.chat-classifier").
        logger_obj = logging.getLogger("ralphman.chat-classifier")
        collector = _Collector()
        logger_obj.addHandler(collector)
        # The logger's effective level would filter DEBUG before the
        # handler sees it; drop it to DEBUG for the test and restore.
        original_level = logger_obj.level
        logger_obj.setLevel(logging.DEBUG)
        try:
            result = chat_classifier.maybe_classify_chat(store, "no-such-chat")
        finally:
            logger_obj.removeHandler(collector)
            logger_obj.setLevel(original_level)
        self.assertFalse(result)
        self.assertTrue(any("no-such-chat" in r.getMessage()
                            for r in records))
        self.assertTrue(all(r.levelno == logging.DEBUG for r in records))


if __name__ == "__main__":
    unittest.main()
