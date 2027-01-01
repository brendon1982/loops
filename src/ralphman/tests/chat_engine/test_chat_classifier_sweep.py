#!/usr/bin/env python3
"""Tests for the stuck-chat recovery sweep (``chat_classifier.sweep_stuck_chats``).

Covers the two stuck states a dead chat consumer leaves behind:

* ``classified = 1`` with a default title and messages (claimed but
  never renamed): the sweep releases the claim and re-enqueues the job,
  and a live consumer renames the chat.
* ``classified = 0`` with a default title and messages: the sweep
  re-enqueues only when no unread job exists above the consumer's
  cursor (a queued job is the live consumer's work — leave it alone).

Plus the invariants: a manually renamed chat is never touched, an empty
chat is never touched, and the sweep is idempotent (running it twice
enqueues at most one job per chat). The watchdog timer path
(``consumer_watchdog.run_stuck_chat_sweep``) is covered too.

The durable queue is pointed at a throwaway board database via
``events_log.set_default_log``; the classifier's model call is faked
through ``chat_classifier``'s ``_test_chat_fn`` seam.

Run with:  python -m unittest ralphman.tests.chat_engine.test_chat_classifier_sweep -v
"""

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "..", ".."))

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "..", "migrations"))

# Per-module guards (network + chat-store flush + client tripwire),
# installed below. The tripwire is the invariant "nothing in a
# service-layer test reaches a real model call": the classifier runs
# against the ``_test_chat_fn`` seam, so a seam miss must fail loudly
# instead of issuing an HTTP call to a real inference engine.
from ralphman.shared import (  # noqa: E402
    chat_store_guard,
    client_tripwire,
    network_guard,
)


def setUpModule():
    """Install every per-module guard (see the comment above the import)."""
    network_guard.setUpModule()
    chat_store_guard.setUpModule()
    client_tripwire.setUpModule()


def tearDownModule():
    """Uninstall every per-module guard; the store guard reports leaks."""
    client_tripwire.tearDownModule()
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()


import ralphman.chat_api  # noqa: E402,F401  (imported for its side effects only)
chat_api = ralphman.chat_api  # noqa: F811
from ralphman.chat_support import chat_classifier  # noqa: E402
from ralphman.consumers import chat as chat_consumer  # noqa: E402
from ralphman.consumers import watchdog as consumer_watchdog  # noqa: E402
import ralphman.events_log  # noqa: E402
import ralphman.paths  # noqa: E402
paths = ralphman.paths  # noqa: F811

# ``consumers.chat`` imports the package-qualified
# ``ralphman.chat_support.chat_classifier``
# and ``ralphman.events_log`` (its try-branch succeeds whenever the
# parent dir is importable), so the top-level modules and the consumer's
# can be two distinct module objects with separate globals (the same
# dual-import pattern ``test_chat_classifier.py`` documents). Alias the
# consumer's objects so the ``_test_chat_fn`` seam and
# ``set_default_log`` below reach the consumer's calls.
chat_classifier = chat_consumer.chat_classifier  # noqa: E402
events_log = chat_consumer.events_log  # noqa: E402

# Canonical snapshot list: every mutable ``paths`` attribute (see
# ``paths_snapshot.py``).
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from paths_snapshot import PATH_ATTRS as _PATH_ATTRS  # noqa: E402
from db_template import PathsTemplateMixin  # noqa: E402


class StuckChatSweepTest(PathsTemplateMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.tmpdir = tempfile.mkdtemp()
        self._orig = {name: getattr(paths, name) for name in _PATH_ATTRS}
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
        # table (the sweep's publish goes through the default log,
        # which must find the schema).
        self.log = events_log.EventLog(
            os.path.join(self.tmpdir, "data", "board.db"),
            journal_mode="OFF")
        events_log.set_default_log(self.log)
        # Test seam: the classifier's model call. Tests replace it with a
        # fake; the default would hit the network.
        self._orig_classify_fn = chat_classifier._test_chat_fn
        chat_classifier._test_chat_fn = None

    def tearDown(self):
        chat_classifier._test_chat_fn = self._orig_classify_fn
        events_log.set_default_log(None)
        # Capture the configured store BEFORE the snapshot restore
        # overwrites ``paths``: the restore swaps the temp store out,
        # and an unclosed store leaks its flush timer (the
        # chat-store-flush guard fails the module otherwise).
        store = paths.chat_store
        for name, value in self._orig.items():
            setattr(paths, name, value)
        if store is not None:
            store.close()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    # -- helpers -----------------------------------------------------------

    def _make_consumer(self, classify_fn=None, store=None):
        """A ChatConsumer wired to this test's store and durable log."""
        return chat_consumer.ChatConsumer(
            store or paths.get_chat_store(), event_log=self.log,
            settings_fn=lambda: {}, classify_fn=classify_fn,
            poll_interval=0.02)

    def _queued_jobs(self, chat_id):
        """The unread ``chat.classify`` rows for ``chat_id`` (probe cursor)."""
        rows = self.log.read_events("probe",
                                    channel=events_log.CHAT_CLASSIFY_TOPIC)
        return [row for row in rows
                if row["payload"].get("chatId") == chat_id]

    def _working_chat(self, title="Recovered Title"):
        """A fake model call that renames the chat to ``title``."""
        def fake_chat(base_url, api_key, model, messages, tools, **kwargs):
            return {"content": title}
        chat_classifier._test_chat_fn = fake_chat

    # -- tests -------------------------------------------------------------

    def test_claimed_but_untitled_chat_is_recovered_and_renamed(self):
        """The core stuck state: claimed, never renamed → recovered."""
        store = paths.get_chat_store()
        chat = store.create_chat()
        chat_id = chat["id"]
        store.add_message(chat_id, "user", "hello")
        store.add_message(chat_id, "assistant", "hi")
        # Simulate the dead consumer: the claim was taken (classified = 1)
        # but the rename never happened (default title).
        store.mark_classified(chat_id)
        self.assertTrue(store.is_classified(chat_id))
        self.assertTrue(chat_classifier.is_default_title(
            store.get_chat(chat_id)["title"]))

        recovered = chat_classifier.sweep_stuck_chats(store, event_log=self.log)

        self.assertEqual(recovered, [chat_id])
        # The claim was released.
        self.assertFalse(store.is_classified(chat_id))
        # The job was re-enqueued exactly once.
        self.assertEqual(len(self._queued_jobs(chat_id)), 1)
        # A live consumer renames the chat.
        self._working_chat()
        consumer = self._make_consumer()
        self.assertEqual(consumer.consume_once(), 1)
        self.assertEqual(store.get_chat(chat_id)["title"], "Recovered Title")
        self.assertTrue(store.is_classified(chat_id))

    def test_unclaimed_chat_with_unread_job_is_left_alone(self):
        """A queued job above the cursor is the consumer's work."""
        store = paths.get_chat_store()
        chat = store.create_chat()
        chat_id = chat["id"]
        store.add_message(chat_id, "user", "hello")
        store.add_message(chat_id, "assistant", "hi")
        # The producer's publish landed but the consumer has not read it.
        events_log.publish(events_log.CHAT_CLASSIFY_TOPIC,
                           events_log.CHAT_CLASSIFY_TOPIC,
                           events_log.contract.make_chat_classify(chat_id))

        recovered = chat_classifier.sweep_stuck_chats(store, event_log=self.log)

        # Nothing to recover: no duplicate publish.
        self.assertEqual(recovered, [])
        self.assertEqual(len(self._queued_jobs(chat_id)), 1)
        # The live consumer still reads the original job.
        self._working_chat()
        consumer = self._make_consumer()
        self.assertEqual(consumer.consume_once(), 1)
        self.assertEqual(store.get_chat(chat_id)["title"], "Recovered Title")

    def test_unclaimed_chat_with_lost_publish_is_re_enqueued(self):
        """No unread job above the cursor → the publish was lost."""
        store = paths.get_chat_store()
        chat = store.create_chat()
        chat_id = chat["id"]
        store.add_message(chat_id, "user", "hello")
        store.add_message(chat_id, "assistant", "hi")
        # No job published at all (the producer's publish was lost).

        recovered = chat_classifier.sweep_stuck_chats(store, event_log=self.log)

        self.assertEqual(recovered, [chat_id])
        self.assertEqual(len(self._queued_jobs(chat_id)), 1)
        self.assertFalse(store.is_classified(chat_id))

    def test_manually_renamed_chat_is_never_touched(self):
        """A non-default title is respected in both stuck states."""
        store = paths.get_chat_store()
        chat = store.create_chat("My Own Title")
        chat_id = chat["id"]
        store.add_message(chat_id, "user", "hello")
        store.add_message(chat_id, "assistant", "hi")
        # Both stuck states, but the title is not the default.
        store.mark_classified(chat_id)

        recovered = chat_classifier.sweep_stuck_chats(store, event_log=self.log)

        self.assertEqual(recovered, [])
        self.assertEqual(self._queued_jobs(chat_id), [])
        # The claim is untouched (the sweep never releases it).
        self.assertTrue(store.is_classified(chat_id))
        self.assertEqual(store.get_chat(chat_id)["title"], "My Own Title")

    def test_empty_chat_is_never_touched(self):
        """A chat with no messages has nothing to classify."""
        store = paths.get_chat_store()
        chat = store.create_chat()
        chat_id = chat["id"]
        store.mark_classified(chat_id)

        recovered = chat_classifier.sweep_stuck_chats(store, event_log=self.log)

        self.assertEqual(recovered, [])
        self.assertEqual(self._queued_jobs(chat_id), [])
        # The claim is untouched.
        self.assertTrue(store.is_classified(chat_id))

    def test_sweep_is_idempotent(self):
        """Running the sweep twice enqueues at most one job per chat."""
        store = paths.get_chat_store()
        chat = store.create_chat()
        chat_id = chat["id"]
        store.add_message(chat_id, "user", "hello")
        store.add_message(chat_id, "assistant", "hi")
        store.mark_classified(chat_id)

        first = chat_classifier.sweep_stuck_chats(store, event_log=self.log)
        second = chat_classifier.sweep_stuck_chats(store, event_log=self.log)

        self.assertEqual(first, [chat_id])
        # The second pass sees the re-enqueued job above the cursor and
        # skips: no duplicate publish.
        self.assertEqual(second, [])
        self.assertEqual(len(self._queued_jobs(chat_id)), 1)

    def test_sweep_is_idempotent_for_lost_publish(self):
        """The unclaimed/lost-publish state is idempotent too."""
        store = paths.get_chat_store()
        chat = store.create_chat()
        chat_id = chat["id"]
        store.add_message(chat_id, "user", "hello")
        store.add_message(chat_id, "assistant", "hi")

        first = chat_classifier.sweep_stuck_chats(store, event_log=self.log)
        second = chat_classifier.sweep_stuck_chats(store, event_log=self.log)

        self.assertEqual(first, [chat_id])
        self.assertEqual(second, [])
        self.assertEqual(len(self._queued_jobs(chat_id)), 1)

    def test_sweep_recovers_mixed_catalogue(self):
        """One pass recovers every stuck chat and skips the healthy ones."""
        store = paths.get_chat_store()
        claimed = store.create_chat()["id"]
        unread = store.create_chat()["id"]
        renamed = store.create_chat()["id"]
        empty = store.create_chat()["id"]  # no messages
        for cid in (claimed, unread, renamed):
            store.add_message(cid, "user", "hello")
        # claimed: classified = 1, default title → recover.
        store.mark_classified(claimed)
        # unread: default title, job queued above the cursor → leave alone.
        events_log.publish(events_log.CHAT_CLASSIFY_TOPIC,
                           events_log.CHAT_CLASSIFY_TOPIC,
                           events_log.contract.make_chat_classify(unread))
        # renamed: manual title → never touched.
        store.rename_chat(renamed, "My Own Title")
        # empty: no messages → never touched.
        # lost: default title, no job published → recover.
        lost = store.create_chat()["id"]
        store.add_message(lost, "user", "hello")

        recovered = chat_classifier.sweep_stuck_chats(store, event_log=self.log)

        self.assertEqual(sorted(recovered), sorted([claimed, lost]))
        self.assertEqual(len(self._queued_jobs(claimed)), 1)
        self.assertEqual(len(self._queued_jobs(unread)), 1)
        self.assertEqual(len(self._queued_jobs(lost)), 1)
        self.assertEqual(self._queued_jobs(renamed), [])
        self.assertEqual(self._queued_jobs(empty), [])

    def test_watchdog_timer_sweep_recovers_stuck_chat(self):
        """``consumer_watchdog.run_stuck_chat_sweep`` runs the same sweep."""
        store = paths.get_chat_store()
        chat = store.create_chat()
        chat_id = chat["id"]
        store.add_message(chat_id, "user", "hello")
        store.add_message(chat_id, "assistant", "hi")
        store.mark_classified(chat_id)

        recovered = consumer_watchdog.run_stuck_chat_sweep()

        self.assertEqual(recovered, [chat_id])
        self.assertFalse(store.is_classified(chat_id))
        self.assertEqual(len(self._queued_jobs(chat_id)), 1)
        # A live consumer renames the chat.
        self._working_chat()
        consumer = self._make_consumer()
        self.assertEqual(consumer.consume_once(), 1)
        self.assertEqual(store.get_chat(chat_id)["title"], "Recovered Title")

    def test_watchdog_work_once_runs_the_sweep(self):
        """The watchdog's timer pass includes the stuck-chat sweep."""
        store = paths.get_chat_store()
        chat = store.create_chat()
        chat_id = chat["id"]
        store.add_message(chat_id, "user", "hello")
        store.add_message(chat_id, "assistant", "hi")
        store.mark_classified(chat_id)

        watchdog = consumer_watchdog.ConsumerWatchdog(poll_interval=0.02)
        watchdog._work_once()

        self.assertFalse(store.is_classified(chat_id))
        self.assertEqual(len(self._queued_jobs(chat_id)), 1)


if __name__ == "__main__":
    unittest.main()
