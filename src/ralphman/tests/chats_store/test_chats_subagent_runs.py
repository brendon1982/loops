#!/usr/bin/env python3
"""Subagent-run persistence tests for the chat storage abstraction.

Covers the ``SubagentRunOperations`` mixin: run-record CRUD in the
catalogue (create/list/status/tallies), run-scoped transcripts in the
parent chat's per-chat database (messages + compactions, seq order with
``after_seq``/``limit``), coexistence/isolation rules, restart
durability, and delete cleanup. Store construction goes through the
shared template harness (``db_template.py``); no test touches the real
``ralphman/data/``.

Run with:  python -m unittest ralphman.tests.chats_store.test_chats_subagent_runs -v
"""

import sys
import unittest

sys.path.insert(0, sys.path[0])
# Per-module guards (network + chat-store flush), installed below.
from ralphman.shared import chat_store_guard, network_guard  # noqa: E402


def setUpModule():
    """Install both per-module guards (network + chat-store flush)."""
    network_guard.setUpModule()
    chat_store_guard.setUpModule()


def tearDownModule():
    """Uninstall both per-module guards; the store guard reports leaks."""
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()


import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# The tree root hosts the shared helper modules; the per-file
# discover run only puts this subfolder on sys.path.
from chats_helpers import (  # noqa: E402
    ChatNotFoundError,
    ChatStore,
    ChatTemplateMixin,
)
from ralphman.chats.subagent_projection import (  # noqa: E402
    SUBAGENT_RUN_STATUS_EVENT,
)
from ralphman.chats.subagent_runs import RUN_STATUSES  # noqa: E402


class SubagentRunRecordTests(ChatTemplateMixin, unittest.TestCase):
    """Run records: create, list, status updates (catalogue rows)."""

    def _make_chat(self, title="A"):
        return self.store.create_chat(title)["id"]

    def test_create_run_defaults(self):
        chat_id = self._make_chat()
        run = self.store.create_subagent_run(chat_id, "Do the thing")
        self.assertEqual(run["chat_id"], chat_id)
        self.assertEqual(run["brief"], "Do the thing")
        self.assertEqual(run["status"], "running")
        self.assertEqual(run["iterations"], 0)
        self.assertEqual(run["tokens_in"], 0)
        self.assertEqual(run["tokens_out"], 0)
        self.assertIsInstance(run["started"], float)
        self.assertIsNone(run["finished"])
        self.assertTrue(run["id"])

    def test_create_run_unknown_chat_raises(self):
        with self.assertRaises(ChatNotFoundError):
            self.store.create_subagent_run("nope", "brief")

    def test_create_run_stores_tool_call_id(self):
        """The parked call id round-trips; the default is None."""
        chat_id = self._make_chat()
        run = self.store.create_subagent_run(chat_id, "brief",
                                             tool_call_id="call-9")
        self.assertEqual(run["tool_call_id"], "call-9")
        self.assertEqual(
            self.store.get_subagent_run(run["id"])["tool_call_id"],
            "call-9")
        plain = self.store.create_subagent_run(chat_id, "brief")
        self.assertEqual(plain["tool_call_id"], None)

    def test_create_run_stores_label(self):
        """The parent-supplied label round-trips; the default is None."""
        chat_id = self._make_chat()
        run = self.store.create_subagent_run(chat_id, "brief",
                                             label="refactor bot")
        self.assertEqual(run["label"], "refactor bot")
        self.assertEqual(
            self.store.get_subagent_run(run["id"])["label"],
            "refactor bot")
        listed = self.store.list_subagent_runs(chat_id)
        self.assertEqual(listed[0]["label"], "refactor bot")
        plain = self.store.create_subagent_run(chat_id, "brief")
        self.assertIsNone(plain["label"])

    def test_list_running_runs_covers_multiple_chats(self):
        """The recovery/pending scan is cross-chat and status-scoped."""
        chat_a = self._make_chat("A")
        chat_b = self._make_chat("B")
        run_a = self.store.create_subagent_run(chat_a, "a")
        run_b = self.store.create_subagent_run(chat_b, "b")
        done = self.store.create_subagent_run(chat_a, "done")
        self.store.finish_subagent_run(done["id"], "complete")
        running = self.store.list_running_subagent_runs()
        self.assertEqual([r["id"] for r in running],
                         [run_a["id"], run_b["id"]])
        self.assertEqual([r["chat_id"] for r in running],
                         [chat_a, chat_b])

    def test_list_runs_per_chat_oldest_start_first(self):
        chat_id = self._make_chat()
        first = self.store.create_subagent_run(chat_id, "one")
        second = self.store.create_subagent_run(chat_id, "two")
        runs = self.store.list_subagent_runs(chat_id)
        self.assertEqual([r["id"] for r in runs], [first["id"], second["id"]])
        self.assertEqual([r["brief"] for r in runs], ["one", "two"])

    def test_two_runs_of_one_chat_coexist(self):
        chat_id = self._make_chat()
        one = self.store.create_subagent_run(chat_id, "a")
        two = self.store.create_subagent_run(chat_id, "b")
        self.assertNotEqual(one["id"], two["id"])
        runs = self.store.list_subagent_runs(chat_id)
        self.assertEqual(len(runs), 2)
        # Each keeps its own brief.
        by_id = {r["id"]: r for r in runs}
        self.assertEqual(by_id[one["id"]]["brief"], "a")
        self.assertEqual(by_id[two["id"]]["brief"], "b")

    def test_runs_of_different_chats_are_isolated(self):
        chat_a = self._make_chat("A")
        chat_b = self._make_chat("B")
        run_a = self.store.create_subagent_run(chat_a, "for A")
        run_b = self.store.create_subagent_run(chat_b, "for B")
        self.assertEqual([r["id"] for r in
                          self.store.list_subagent_runs(chat_a)],
                         [run_a["id"]])
        self.assertEqual([r["id"] for r in
                          self.store.list_subagent_runs(chat_b)],
                         [run_b["id"]])

    def test_update_status_and_tallies(self):
        chat_id = self._make_chat()
        run = self.store.create_subagent_run(chat_id, "brief")
        updated = self.store.update_subagent_run_status(
            run["id"], "complete", iterations=7, tokens_in=100,
            tokens_out=42, finished=True)
        self.assertEqual(updated["status"], "complete")
        self.assertEqual(updated["iterations"], 7)
        self.assertEqual(updated["tokens_in"], 100)
        self.assertEqual(updated["tokens_out"], 42)
        self.assertIsInstance(updated["finished"], float)
        # Plain column update: omitted fields keep their values.
        self.assertEqual(updated["brief"], "brief")

    def test_update_status_invalid_and_unknown(self):
        chat_id = self._make_chat()
        run = self.store.create_subagent_run(chat_id, "brief")
        with self.assertRaises(ValueError):
            self.store.update_subagent_run_status(run["id"], "exploded")
        with self.assertRaises(KeyError):
            self.store.update_subagent_run_status("no-such-run", "complete")
        self.assertEqual(self.store.get_subagent_run(run["id"])["status"],
                         "running")

    def test_get_subagent_run_unknown_raises_key_error(self):
        with self.assertRaises(KeyError):
            self.store.get_subagent_run("no-such-run")

    def test_status_vocabulary(self):
        self.assertEqual(
            RUN_STATUSES, ("running", "complete", "failed", "cancelled"))

    def test_delete_chat_removes_run_rows(self):
        chat_id = self._make_chat()
        run = self.store.create_subagent_run(chat_id, "brief")
        self.store.delete_chat(chat_id)
        self.assertEqual(self.store.list_subagent_runs(chat_id), [])
        with self.assertRaises(KeyError):
            self.store.get_subagent_run(run["id"])

    def test_run_records_survive_restart(self):
        """The transcripts survive a restart: a fresh store on the same
        catalogue sees the run records and their stored state."""
        chat_id = self._make_chat()
        run = self.store.create_subagent_run(chat_id, "brief")
        self.store.update_subagent_run_status(
            run["id"], "failed", iterations=3, finished=True)
        self.store.close()
        # setUp's tearDown would close it again; reopening is fine.
        self.store = ChatStore(self.catalogue, journal_mode="OFF")
        runs = self.store.list_subagent_runs(chat_id)
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]["status"], "failed")
        self.assertEqual(runs[0]["iterations"], 3)
        self.assertIsNotNone(runs[0]["finished"])


class SubagentTranscriptTests(ChatTemplateMixin, unittest.TestCase):
    """Run-scoped transcripts in the parent chat's per-chat database."""

    def setUp(self):
        super().setUp()
        self.chat_id = self.store.create_chat("A")["id"]
        self.run = self.store.create_subagent_run(self.chat_id, "brief")

    def test_append_and_list_in_seq_order(self):
        first = self.store.append_subagent_message(
            self.run["id"], "user", "task please")
        second = self.store.append_subagent_message(
            self.run["id"], "assistant", "on it")
        self.assertGreater(second["seq"], first["seq"])
        rows = self.store.list_subagent_messages(self.run["id"])
        self.assertEqual([r["seq"] for r in rows],
                         [first["seq"], second["seq"]])
        self.assertEqual([r["content"] for r in rows],
                         ["task please", "on it"])

    def test_after_seq_and_limit(self):
        seqs = []
        for index in range(5):
            message = self.store.append_subagent_message(
                self.run["id"], "user", "m%d" % index)
            seqs.append(message["seq"])
        rows = self.store.list_subagent_messages(self.run["id"],
                                                 after_seq=seqs[1])
        self.assertEqual([r["content"] for r in rows], ["m2", "m3", "m4"])
        rows = self.store.list_subagent_messages(self.run["id"], limit=2)
        self.assertEqual([r["content"] for r in rows], ["m0", "m1"])
        rows = self.store.list_subagent_messages(
            self.run["id"], after_seq=seqs[3], limit=1)
        self.assertEqual([r["content"] for r in rows], ["m4"])

    def test_chat_messages_and_run_transcripts_are_scoped(self):
        """Chat rows carry NULL and never appear in a run listing; a
        run's rows never leak into the chat's own message list."""
        self.store.add_message(self.chat_id, "user", "chat")
        run_message = self.store.append_subagent_message(
            self.run["id"], "user", "run")
        chat_rows = self.store.list_messages(self.chat_id)
        self.assertEqual([m["content"] for m in chat_rows], ["chat"])
        self.assertNotEqual(chat_rows[0]["seq"], run_message["seq"])
        run_rows = self.store.list_subagent_messages(self.run["id"])
        self.assertEqual([m["content"] for m in run_rows], ["run"])

    def test_two_runs_of_one_chat_have_separate_transcripts(self):
        other = self.store.create_subagent_run(self.chat_id, "other brief")
        self.store.append_subagent_message(self.run["id"], "user", "mine")
        self.store.append_subagent_message(other["id"], "user", "theirs")
        self.assertEqual(
            [m["content"]
             for m in self.store.list_subagent_messages(self.run["id"])],
            ["mine"])
        self.assertEqual(
            [m["content"]
             for m in self.store.list_subagent_messages(other["id"])],
            ["theirs"])

    def test_invalid_role_rejected(self):
        with self.assertRaises(ValueError):
            self.store.append_subagent_message(self.run["id"], "wizard", "x")

    def test_compaction_record_and_read(self):
        record = self.store.record_subagent_compaction(
            self.run["id"], ["call-1", "call-2"], "early context")
        self.assertEqual(record["tool_call_ids"], ["call-1", "call-2"])
        self.assertEqual(record["summary"], "early context")
        records = self.store.list_subagent_compactions(self.run["id"])
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["id"], record["id"])
        # The chat's own compaction list is untouched.
        self.assertEqual(self.store.list_compactions(self.chat_id), [])

    def test_compactions_scoped_between_runs_and_chat(self):
        other = self.store.create_subagent_run(self.chat_id, "other")
        self.store.record_compaction(self.chat_id, ["c0"], "chat summary")
        self.store.record_subagent_compaction(self.run["id"], ["c1"], "run")
        self.store.record_subagent_compaction(other["id"], ["c2"], "other")
        self.assertEqual(
            [c["summary"] for c in
             self.store.list_compactions(self.chat_id)],
            ["chat summary"])
        self.assertEqual(
            [c["summary"] for c in
             self.store.list_subagent_compactions(self.run["id"])],
            ["run"])
        self.assertEqual(
            [c["summary"] for c in
             self.store.list_subagent_compactions(other["id"])],
            ["other"])

    def test_unknown_run_raises(self):
        with self.assertRaises(KeyError):
            self.store.list_subagent_messages("no-such-run")
        with self.assertRaises(KeyError):
            self.store.record_subagent_compaction("no-such-run", [], "x")

    def test_transcript_survives_restart_and_resume(self):
        """The run can be resumed from stored state: a fresh store on
        the same files returns the transcript and the run record."""
        self.store.append_subagent_message(self.run["id"], "user", "task")
        self.store.append_subagent_message(self.run["id"], "assistant",
                                           "working")
        run_id = self.run["id"]
        self.store.close()
        self.store = ChatStore(self.catalogue, journal_mode="OFF")
        rows = self.store.list_subagent_messages(run_id)
        self.assertEqual([r["content"] for r in rows], ["task", "working"])
        self.assertEqual(self.store.get_subagent_run(run_id)["brief"],
                         "brief")


class SubagentRunStatusPublishTests(ChatTemplateMixin, unittest.TestCase):
    """The terminal-finish publish seam: ``finish_subagent_run`` is the
    single funnel every finish path passes through, so one publish site
    there covers complete/failed/cancelled from every caller.

    The bus is captured by replacing ``events.bus.publish`` with a
    recorder (the same monkeypatch pattern the board-publish tests use);
    the recorder stamps the committed row so the publish-after-commit
    ordering is asserted, not assumed.
    """

    def setUp(self):
        super().setUp()
        self.chat_id = self.store.create_chat("A")["id"]
        self.published: list[tuple] = []
        self._install_capture()

    def _install_capture(self):
        # Same lazy import the production publisher uses: the bus
        # module may be top-level ``events`` or the ``ralphman`` twin
        # depending on sys.path layout (see subagent_projection).
        try:
            import ralphman.events as event_bus_module
        except ImportError:  # running with ralphman/ on sys.path
            from ralphman import events as event_bus_module
        store = self.store
        published = self.published

        def _capture(chat_id, event_type, payload):
            # Read the committed row at publish time: an event that
            # fires before the commit would see the old status.
            published.append(
                (chat_id, event_type, dict(payload),
                 store.get_subagent_run(payload["runId"])["status"]))

        self._orig_publish = event_bus_module.bus.publish
        event_bus_module.bus.publish = _capture
        self.addCleanup(self._restore_publish)

    def _restore_publish(self):
        try:
            import ralphman.events as event_bus_module
        except ImportError:  # running with ralphman/ on sys.path
            from ralphman import events as event_bus_module
        event_bus_module.bus.publish = self._orig_publish

    def test_every_terminal_status_publishes_once_after_commit(self):
        for status in ("complete", "failed", "cancelled"):
            with self.subTest(status=status):
                self.published.clear()
                run = self.store.create_subagent_run(self.chat_id, "brief")
                finished = self.store.finish_subagent_run(
                    run["id"], status, error="boom" if status == "failed"
                    else None)
                self.assertEqual(finished["status"], status)
                self.assertEqual(len(self.published), 1)
                chat_id, event_type, payload, committed = (
                    self.published[0])
                self.assertEqual(event_type, SUBAGENT_RUN_STATUS_EVENT)
                self.assertEqual(chat_id, self.chat_id)
                self.assertEqual(payload, {"chatId": self.chat_id,
                                           "runId": run["id"],
                                           "status": status})
                # The row was already terminal when the publish ran.
                self.assertEqual(committed, status)

    def test_plain_status_update_publishes_nothing(self):
        """Only the terminal funnel publishes; ``update_subagent_run_status``
        stays a plain column update with no event side effect."""
        run = self.store.create_subagent_run(self.chat_id, "brief")
        self.store.update_subagent_run_status(run["id"], "complete",
                                              finished=True)
        self.assertEqual(self.published, [])

    def test_publish_failure_never_breaks_the_finish(self):
        """Best-effort contract: an exploding publish still leaves the
        terminal row committed and returned intact."""
        def _explode(chat_id, event_type, payload):
            raise RuntimeError("bus is down")

        try:
            import ralphman.events as event_bus_module
        except ImportError:  # running with ralphman/ on sys.path
            from ralphman import events as event_bus_module
        event_bus_module.bus.publish = _explode
        run = self.store.create_subagent_run(self.chat_id, "brief")
        finished = self.store.finish_subagent_run(
            run["id"], "complete", report={"summary": "done"})
        self.assertEqual(finished["status"], "complete")
        self.assertEqual(finished["report"], {"summary": "done"})
        self.assertEqual(self.store.get_subagent_run(run["id"])["status"],
                         "complete")

    def test_finish_validations_publish_nothing(self):
        """A rejected finish (bad status, unknown run) never publishes."""
        run = self.store.create_subagent_run(self.chat_id, "brief")
        with self.assertRaises(ValueError):
            self.store.finish_subagent_run(run["id"], "running")
        with self.assertRaises(KeyError):
            self.store.finish_subagent_run("no-such-run", "complete")
        self.assertEqual(self.published, [])
